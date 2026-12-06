#!/usr/bin/env perl
# ACVP adapter for OpenSSL ML-KEM and ML-DSA. Reads a prompt, sends each case
# to the C helper, and prints the ACVP response on stdout.
use strict;
use warnings;

use IO::Handle;
use IPC::Open2;
use JSON::PP qw(decode_json encode_json);

my %MODES = map { $_ => 1 }
    qw(mlkem-keygen mlkem-encapdecap mldsa-keygen mldsa-siggen mldsa-sigver);

sub token {
    my ($value) = @_;
    return defined($value) && length($value) ? $value : '-';
}

sub verdict {
    my ($flag) = @_;
    return $flag eq '1' ? JSON::PP::true : JSON::PP::false;
}

# OpenSSL's ML-DSA has no HashML-DSA mode, but pre-hash inputs can be prepared
# by the helper and signed through the raw encoding, so every group is answered.
sub supported {
    return 1;
}

sub answer {
    my ($ask, $mode, $group, $test) = @_;
    my $name = $group->{parameterSet};
    my %out = (tcId => $test->{tcId});

    if ($mode eq 'mlkem-keygen') {
        @out{qw(ek dk)} = $ask->('KEM_KEYGEN', $name, $test->{d} . $test->{z});
    }
    elsif ($mode eq 'mldsa-keygen') {
        @out{qw(pk sk)} = $ask->('DSA_KEYGEN', $name, $test->{seed});
    }
    elsif ($mode eq 'mlkem-encapdecap') {
        my $function = $group->{function};
        if ($function eq 'encapsulation') {
            @out{qw(c k)} = $ask->('KEM_ENCAP', $name, $test->{ek}, $test->{m});
        }
        elsif ($function eq 'decapsulation') {
            ($out{k}) = ($group->{keyFormat} // '') eq 'seed'
                ? $ask->('KEM_DECAP_SEED', $name, $test->{d} . $test->{z}, $test->{c})
                : $ask->('KEM_DECAP', $name, $test->{dk}, $test->{c});
        }
        elsif ($function eq 'encapsulationKeyCheck') {
            $out{testPassed} = verdict($ask->('KEM_EKCHECK', $name, $test->{ek}));
        }
        elsif ($function eq 'decapsulationKeyCheck') {
            $out{testPassed} = verdict($ask->('KEM_DKCHECK', $name, $test->{dk}));
        }
        else {
            die "unknown ML-KEM function '$function'\n";
        }
    }
    else {
        # External signs M under a context. Internal signs M' as given, or a
        # precomputed mu when externalMu is set. Pre-hash groups have no
        # provider algorithm, so the helper builds their M' (FIPS 204
        # Algorithms 4 and 5) and it is signed through the raw encoding.
        my $internal = ($group->{signatureInterface} // '') eq 'internal';
        my $mu = $internal && $group->{externalMu} ? 1 : 0;
        my $prehash = !$internal
            && ($group->{preHash} // 'pure') eq 'preHash';
        my @input;
        if ($prehash) {
            my ($mprime) = $ask->('PREHASH', $test->{hashAlg},
                                  token($test->{context}),
                                  token($test->{message}));
            @input = ($mprime, '-', 0, 0);
        }
        else {
            @input = (
                token($mu ? $test->{mu} : $test->{message}),
                token($internal ? '' : $test->{context}),
                $internal ? 0 : 1,
                $mu,
            );
        }
        if ($mode eq 'mldsa-siggen') {
            my $rnd = $group->{deterministic} ? '-' : $test->{rnd};
            ($out{signature}) = $ask->('DSA_SIGN', $name, $test->{sk}, @input, $rnd);
        }
        else {
            $out{testPassed} = verdict($ask->(
                'DSA_VERIFY', $name, $test->{pk}, @input, $test->{signature}));
        }
    }
    return \%out;
}

die "usage: pqc_acvp.pl MODE PROMPT HELPER\n" if @ARGV != 3;
my ($mode, $prompt_path, $binary) = @ARGV;
die "unknown mode '$mode'\n" if !$MODES{$mode};

my $prompt = do {
    open my $fh, '<', $prompt_path or die "cannot open $prompt_path: $!\n";
    local $/;
    decode_json(scalar <$fh>);
};

my $pid = open2(my $reader, my $writer, $binary);
$writer->autoflush(1);
my $ask = sub {
    my @words = @_;
    print {$writer} join(' ', @words), "\n";
    my $reply = <$reader>;
    die "helper produced no reply to $words[0]\n" if !defined $reply;
    chomp $reply;
    die "helper failed $words[0] for $words[1]: $reply\n" if $reply !~ /^OK(?: (.*))?$/;
    return split / /, $1 // '';
};

my %names = map { $_->{parameterSet} => 1 }
    grep { supported($mode, $_) } @{$prompt->{testGroups}};
my @unavailable = grep { ($ask->('AVAIL', $_))[0] ne '1' } sort keys %names;
if (@unavailable) {
    close $writer;
    waitpid($pid, 0);
    print encode_json({
        acvpStatus => 'NOT_RUN',
        reason => 'OpenSSL does not provide: ' . join(', ', @unavailable),
    }), "\n";
    exit 0;
}

my @groups;
for my $group (@{$prompt->{testGroups}}) {
    next if !supported($mode, $group);
    push @groups, {
        tgId => $group->{tgId},
        tests => [map { answer($ask, $mode, $group, $_) } @{$group->{tests}}],
    };
}

close $writer;
waitpid($pid, 0);
die "helper exited " . ($? >> 8) . "\n" if $? != 0;
print encode_json({vsId => $prompt->{vsId}, testGroups => \@groups}), "\n";
