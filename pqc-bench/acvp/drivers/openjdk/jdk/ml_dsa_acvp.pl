#!/usr/bin/env perl
# ACVP adapter for the JDK's ML-DSA. Reads a prompt, sends each case to the
# Java helper, and prints the ACVP response on stdout.
use strict;
use warnings;

use IO::Handle;
use IPC::Open2;
use JSON::PP qw(decode_json encode_json);

my %MODES = (keygen => 1, siggen => 1, sigver => 1);

sub token {
    my ($value) = @_;
    return defined($value) && length($value) ? $value : '-';
}

# The unchanged JDK has no precomputed-mu entry point. HashML-DSA inputs
# can be prepared by the adapter and passed to its existing internal methods.
sub supported {
    my ($mode, $group) = @_;
    return 1 if $mode eq 'keygen';
    return 0 if $group->{externalMu};
    return 1;
}

# FIPS 204 Algorithm 2: external signing works on M' = 0 || |ctx| || ctx || M;
# internal groups supply M' directly. Algorithms 4/5 use a pre-hash, its OID,
# and domain byte 1 instead; the helper prepares that input.
sub message_prime {
    my ($ask, $group, $test) = @_;
    return token($test->{message}) if ($group->{signatureInterface} // '') eq 'internal';
    my $context = $test->{context} // '';
    die "context exceeds 255 bytes\n" if length($context) > 510;
    if (($group->{preHash} // 'pure') eq 'preHash') {
        my ($mprime) = $ask->('PREHASH', $test->{hashAlg}, token($context), token($test->{message}));
        return $mprime;
    }
    return sprintf('00%02x', length($context) / 2) . $context . ($test->{message} // '');
}

sub answer {
    my ($ask, $mode, $group, $test) = @_;
    my $name = $group->{parameterSet};
    my %out = (tcId => $test->{tcId});

    if ($mode eq 'keygen') {
        @out{qw(pk sk)} = $ask->('KEYGEN', $name, $test->{seed});
    }
    elsif ($mode eq 'siggen') {
        my $rnd = $group->{deterministic} ? '00' x 32 : $test->{rnd};
        ($out{signature}) = $ask->('SIGN', $name, $test->{sk}, message_prime($ask, $group, $test), $rnd);
    }
    else {
        my ($passed) = $ask->('VERIFY', $name, $test->{pk}, message_prime($ask, $group, $test), $test->{signature});
        $out{testPassed} = $passed eq '1' ? JSON::PP::true : JSON::PP::false;
    }
    return \%out;
}

die "usage: ml_dsa_acvp.pl keygen|siggen|sigver PROMPT HELPER-COMMAND...\n" if @ARGV < 3;
my ($mode, $prompt_path, @helper) = @ARGV;
die "unknown mode '$mode'\n" if !$MODES{$mode};

my $prompt = do {
    open my $fh, '<', $prompt_path or die "cannot open $prompt_path: $!\n";
    local $/;
    decode_json(scalar <$fh>);
};

my $pid = open2(my $reader, my $writer, @helper);
$writer->autoflush(1);
my $ask = sub {
    my @words = @_;
    print {$writer} join(' ', @words), "\n";
    my $reply = <$reader>;
    die "helper produced no reply to $words[0]\n" if !defined $reply;
    chomp $reply;
    die "helper failed $words[0]: $reply\n" if $reply !~ /^OK(?: (.*))?$/;
    return split / /, $1 // '';
};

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
