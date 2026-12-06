#!/usr/bin/env perl
# ACVP adapter for the JDK's ML-KEM. Reads a prompt, sends each case to the
# Java helper, and prints the ACVP response on stdout.
use strict;
use warnings;

use IO::Handle;
use IPC::Open2;
use JSON::PP qw(decode_json encode_json);

sub verdict {
    my ($flag) = @_;
    return $flag eq '1' ? JSON::PP::true : JSON::PP::false;
}

sub answer {
    my ($ask, $mode, $group, $test) = @_;
    my $name = $group->{parameterSet};
    my %out = (tcId => $test->{tcId});

    if ($mode eq 'keygen') {
        @out{qw(ek dk)} = $ask->('KEYGEN', $name, $test->{d}, $test->{z});
        return \%out;
    }
    my $function = $group->{function};
    if ($function eq 'encapsulation') {
        @out{qw(c k)} = $ask->('ENCAP', $name, $test->{ek}, $test->{m});
    }
    elsif ($function eq 'decapsulation') {
        ($out{k}) = ($group->{keyFormat} // '') eq 'seed'
            ? $ask->('DECAP_SEED', $name, $test->{d}, $test->{z}, $test->{c})
            : $ask->('DECAP', $name, $test->{dk}, $test->{c});
    }
    elsif ($function eq 'encapsulationKeyCheck') {
        $out{testPassed} = verdict($ask->('EKCHECK', $name, $test->{ek}));
    }
    elsif ($function eq 'decapsulationKeyCheck') {
        $out{testPassed} = verdict($ask->('DKCHECK', $name, $test->{dk}));
    }
    else {
        die "unknown ML-KEM function '$function'\n";
    }
    return \%out;
}

die "usage: ml_kem_acvp.pl keygen|encapdecap PROMPT HELPER-COMMAND...\n" if @ARGV < 3;
my ($mode, $prompt_path, @helper) = @ARGV;
die "unknown mode '$mode'\n" if $mode ne 'keygen' && $mode ne 'encapdecap';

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

my ($available) = $ask->('AVAIL');
if ($available ne '1') {
    close $writer;
    waitpid($pid, 0);
    print encode_json({
        acvpStatus => 'NOT_RUN',
        reason => 'no installed JCA provider offers ML-KEM; implementation patch was not applied',
    }), "\n";
    exit 0;
}

my @groups = map {
    my $group = $_;
    {tgId => $group->{tgId}, tests => [map { answer($ask, $mode, $group, $_) } @{$group->{tests}}]};
} @{$prompt->{testGroups}};

close $writer;
waitpid($pid, 0);
die "helper exited " . ($? >> 8) . "\n" if $? != 0;
print encode_json({vsId => $prompt->{vsId}, testGroups => \@groups}), "\n";
