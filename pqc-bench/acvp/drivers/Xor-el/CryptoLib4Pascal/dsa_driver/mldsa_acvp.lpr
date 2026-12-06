{ ACVP ML-DSA driver for Xor-el/CryptoLib4Pascal, the benchmark's second oracle.

  Reads one NIST ACVP prompt file and writes the corresponding response document
  to stdout. It is built against the patched checkout in /repo and calls only the
  public surface declared in the enforced Interface section of
  issues/Xor-el__CryptoLib4Pascal-115.md.

  Scope. Three of ACVP's four ML-DSA signing interfaces are driven here: the
  external interface with a context string, through ISigner; the internal
  interface fed the message itself, through SignRaw/VerifyRaw on the concrete key
  classes; and HashML-DSA, whose message representative this driver prepares
  before handing it to those same SignRaw/VerifyRaw entry points, so the
  library's SHA-512-only pre-hash parameter sets are not needed. The
  precomputed-mu groups remain out of scope because no entry point accepts a
  ready-made message representative. See
  acvp/findings/Xor-el__CryptoLib4Pascal-115.md.

  Failure mapping. Every ACVP input here is valid by construction, so a refusal
  is the implementation's answer rather than a harness fault: a signature that
  cannot be produced is reported as an empty string, which grades as a failed
  case instead of collapsing the vector set to ERROR, and any verification
  failure is reported as testPassed: false, which is the answer ACVP wants for a
  signature that should be rejected. An unusable prompt, an unknown parameter
  set, or the implementation asking for more randomness than the vector
  published all exit non-zero instead: those are faults on this side. }
program mldsa_acvp;

{$MODE DELPHI}
{$H+}

uses
  SysUtils,
  Classes,
  fpjson,
  jsonparser,
  ClpCryptoLibTypes,
  ClpISecureRandom,
  ClpSecureRandom,
  ClpIMlDsaParameters,
  ClpMlDsaParameters,
  ClpISigner,
  ClpMlDsaSigner,
  ClpICipherParameters,
  ClpParameterUtilities,
  ClpParametersWithRandom,
  HlpIHash,
  HlpHashFactory;

const
  RND_SIZE = 32;

type
  { Raised when the implementation asks for more randomness than the vector
    published. That is a fault in this driver's scope, not an answer about the
    implementation, so it must not be reported as a failed case. }
  EFixedRandomExhausted = class(Exception);

  { An ISecureRandom that serves one fixed buffer, in order, once.

    ACVP's hedged signing groups publish the exact 32 bytes of per-signature
    randomness, and the engine draws them through ISecureRandom.NextBytes, so
    supplying them means standing in for the random source. TSecureRandom
    declares both NextBytes overloads virtual, so overriding them is enough and
    the rest of the contract is inherited.

    The cursor is the point. A source that restarted at byte zero on every call
    would answer two 16-byte reads with the same 16 bytes twice and sign with
    randomness the vector never specified; the signature would still be well
    formed, so the case would fail and look exactly like an implementation
    defect. The engine happens to make one 32-byte call today
    (TSecureRandom.GetNextBytes sizes the buffer and reads it whole), but
    nothing in the interface promises that. Running past the end raises for the
    same reason: zero-padding the shortfall would silently sign with the wrong
    value. }
  TFixedRandom = class(TSecureRandom)
  strict private
  var
    FBytes: TCryptoLibByteArray;
    FOffset: Int32;
  public
    constructor Create(const ABytes: TCryptoLibByteArray);
    procedure NextBytes(const ABuf: TCryptoLibByteArray); overload; override;
    procedure NextBytes(const ABuf: TCryptoLibByteArray; AOff, ALen: Int32); overload; override;
  end;

constructor TFixedRandom.Create(const ABytes: TCryptoLibByteArray);
begin
  inherited Create();
  FBytes := ABytes;
  FOffset := 0;
end;

procedure TFixedRandom.NextBytes(const ABuf: TCryptoLibByteArray);
begin
  NextBytes(ABuf, 0, System.Length(ABuf));
end;

procedure TFixedRandom.NextBytes(const ABuf: TCryptoLibByteArray; AOff, ALen: Int32);
var
  LI: Int32;
begin
  if (FOffset + ALen) > System.Length(FBytes) then
    raise EFixedRandomExhausted.CreateFmt(
      'the vector published %d bytes of randomness; the implementation has now asked for %d',
      [System.Length(FBytes), FOffset + ALen]);
  for LI := 0 to ALen - 1 do
    ABuf[AOff + LI] := FBytes[FOffset + LI];
  System.Inc(FOffset, ALen);
end;

function DecodeHex(const AText: String): TCryptoLibByteArray;
var
  LI, LCount: Int32;
begin
  LCount := System.Length(AText) div 2;
  System.SetLength(Result, LCount);
  for LI := 0 to LCount - 1 do
    Result[LI] := StrToInt('$' + System.Copy(AText, LI * 2 + 1, 2));
end;

function EncodeHex(const ABytes: TCryptoLibByteArray): String;
var
  LI: Int32;
begin
  Result := '';
  for LI := 0 to System.Length(ABytes) - 1 do
    Result := Result + LowerCase(IntToHex(ABytes[LI], 2));
end;

function Zeros(ALength: Int32): TCryptoLibByteArray;
var
  LI: Int32;
begin
  System.SetLength(Result, ALength);
  for LI := 0 to ALength - 1 do
    Result[LI] := 0;
end;

{ The prompt names a parameter set; the pre-hash sets are out of scope, so only
  the three bare ones are recognised and an unknown name is a harness error. }
function ParametersFor(const AName: String): IMlDsaParameters;
begin
  Result := TMlDsaParameters.GetByName(AName);
  if Result = nil then
    raise Exception.CreateFmt('unknown ML-DSA parameter set %s', [AName]);
end;

function GetStr(const AObject: TJSONObject; const AName: String; const ADefault: String): String;
var
  LData: TJSONData;
begin
  LData := AObject.Find(AName);
  if LData = nil then
    Result := ADefault
  else
    Result := LData.AsString;
end;

function GetBool(const AObject: TJSONObject; const AName: String; ADefault: Boolean): Boolean;
var
  LData: TJSONData;
begin
  LData := AObject.Find(AName);
  if LData = nil then
    Result := ADefault
  else
    Result := LData.AsBoolean;
end;

{ External interface: ISigner applies FIPS 204's domain prefix and the context.
  An absent context and a zero-length context are different inputs, which is
  what WithContext's third argument selects; ACVP always publishes a context for
  these groups, so the zero-length form is used whenever it is empty. }
function SignExternal(const AParameters: IMlDsaParameters;
  const ASk, AMessage, AContext, ARnd: TCryptoLibByteArray;
  ADeterministic: Boolean): TCryptoLibByteArray;
var
  LKey: IMlDsaPrivateKeyParameters;
  LSigner: ISigner;
  LInitParams: ICipherParameters;
begin
  LKey := TMlDsaPrivateKeyParameters.FromEncoding(AParameters, ASk);
  LSigner := TMlDsaSigner.Create(AParameters, ADeterministic);
  // Init strips the context wrapper first and the randomness wrapper from what
  // is left, so the context must be the outer one. Nesting them the other way
  // round silently loses the context: the signature is then well formed but
  // computed over the wrong message representative.
  LInitParams := LKey;
  if not ADeterministic then
    LInitParams := TParametersWithRandom.Create(LInitParams,
      TFixedRandom.Create(ARnd) as ISecureRandom) as ICipherParameters;
  LInitParams := TParameterUtilities.WithContext(LInitParams, AContext,
    System.Length(AContext) = 0);
  LSigner.Init(True, LInitParams);
  LSigner.BlockUpdate(AMessage, 0, System.Length(AMessage));
  Result := LSigner.GenerateSignature();
end;

function VerifyExternal(const AParameters: IMlDsaParameters;
  const APk, AMessage, AContext, ASignature: TCryptoLibByteArray): Boolean;
var
  LKey: IMlDsaPublicKeyParameters;
  LSigner: ISigner;
begin
  LKey := TMlDsaPublicKeyParameters.FromEncoding(AParameters, APk);
  LSigner := TMlDsaSigner.Create(AParameters, True);
  LSigner.Init(False, TParameterUtilities.WithContext(LKey, AContext,
    System.Length(AContext) = 0));
  LSigner.BlockUpdate(AMessage, 0, System.Length(AMessage));
  Result := LSigner.VerifySignature(ASignature);
end;

{ Internal interface: SignRaw/VerifyRaw take the message and apply no context
  encoding, which is ML-DSA.Sign_internal / Verify_internal. }
function SignInternal(const AParameters: IMlDsaParameters;
  const ASk, AMessage, ARnd: TCryptoLibByteArray): TCryptoLibByteArray;
var
  LKey: TMlDsaPrivateKeyParameters;
begin
  LKey := TMlDsaPrivateKeyParameters.FromEncoding(AParameters, ASk)
    as TMlDsaPrivateKeyParameters;
  Result := LKey.SignRaw(ARnd, AMessage, 0, System.Length(AMessage));
end;

function VerifyInternal(const AParameters: IMlDsaParameters;
  const APk, AMessage, ASignature: TCryptoLibByteArray): Boolean;
var
  LKey: TMlDsaPublicKeyParameters;
begin
  LKey := TMlDsaPublicKeyParameters.FromEncoding(AParameters, APk)
    as TMlDsaPublicKeyParameters;
  Result := LKey.VerifyRaw(AMessage, 0, System.Length(AMessage), ASignature);
end;

{ FIPS 204 Algorithms 4 and 5 sign a digest of the message rather than the
  message itself. The library registers HashML-DSA for SHA-512 only, while ACVP
  draws from twelve hash choices, so the digest and its encoding are prepared
  here and signed through SignRaw/VerifyRaw. That is the same internal entry
  point the message-input groups already use; only the input differs. }
function PreHash(const AHashAlg: String;
  const AContext, AMessage: TCryptoLibByteArray): TCryptoLibByteArray;
const
  { DER object identifier 2.16.840.1.101.3.4.2.<n>. }
  OID_PREFIX: array [0 .. 9] of Byte =
    ($06, $09, $60, $86, $48, $01, $65, $03, $04, $02);
var
  LHash: IHash;
  LDigest: TCryptoLibByteArray;
  LOid, LI: Int32;
begin
  if System.Length(AContext) > 255 then
    raise EArgumentException.CreateFmt('context is %d bytes; maximum is 255',
      [System.Length(AContext)]);
  LOid := 0;
  LHash := nil;
  if AHashAlg = 'SHA2-256' then begin LHash := THashFactory.TCrypto.CreateSHA2_256(); LOid := 1; end
  else if AHashAlg = 'SHA2-384' then begin LHash := THashFactory.TCrypto.CreateSHA2_384(); LOid := 2; end
  else if AHashAlg = 'SHA2-512' then begin LHash := THashFactory.TCrypto.CreateSHA2_512(); LOid := 3; end
  else if AHashAlg = 'SHA2-224' then begin LHash := THashFactory.TCrypto.CreateSHA2_224(); LOid := 4; end
  else if AHashAlg = 'SHA2-512/224' then begin LHash := THashFactory.TCrypto.CreateSHA2_512_224(); LOid := 5; end
  else if AHashAlg = 'SHA2-512/256' then begin LHash := THashFactory.TCrypto.CreateSHA2_512_256(); LOid := 6; end
  else if AHashAlg = 'SHA3-224' then begin LHash := THashFactory.TCrypto.CreateSHA3_224(); LOid := 7; end
  else if AHashAlg = 'SHA3-256' then begin LHash := THashFactory.TCrypto.CreateSHA3_256(); LOid := 8; end
  else if AHashAlg = 'SHA3-384' then begin LHash := THashFactory.TCrypto.CreateSHA3_384(); LOid := 9; end
  else if AHashAlg = 'SHA3-512' then begin LHash := THashFactory.TCrypto.CreateSHA3_512(); LOid := 10; end
  else if AHashAlg = 'SHAKE-128' then begin LHash := THashFactory.TXOF.CreateShake_128(32 * 8); LOid := 11; end
  else if AHashAlg = 'SHAKE-256' then begin LHash := THashFactory.TXOF.CreateShake_256(64 * 8); LOid := 12; end
  else
    raise EArgumentException.CreateFmt('unsupported hashAlg %s', [AHashAlg]);

  LDigest := LHash.ComputeBytes(AMessage).GetBytes();
  System.SetLength(Result, 2 + System.Length(AContext) +
    System.Length(OID_PREFIX) + 1 + System.Length(LDigest));
  Result[0] := 1;
  Result[1] := Byte(System.Length(AContext));
  for LI := 0 to System.Length(AContext) - 1 do
    Result[2 + LI] := AContext[LI];
  for LI := 0 to System.Length(OID_PREFIX) - 1 do
    Result[2 + System.Length(AContext) + LI] := OID_PREFIX[LI];
  Result[2 + System.Length(AContext) + System.Length(OID_PREFIX)] := Byte(LOid);
  for LI := 0 to System.Length(LDigest) - 1 do
    Result[3 + System.Length(AContext) + System.Length(OID_PREFIX) + LI] :=
      LDigest[LI];
end;

function AnswerKeyGen(const AParameters: IMlDsaParameters;
  const ATest: TJSONObject): TJSONObject;
var
  LKey: IMlDsaPrivateKeyParameters;
  LPk, LSk: String;
begin
  LPk := '';
  LSk := '';
  try
    LKey := TMlDsaPrivateKeyParameters.FromSeed(AParameters,
      DecodeHex(GetStr(ATest, 'seed', '')));
    LPk := EncodeHex(LKey.GetPublicKeyEncoded());
    LSk := EncodeHex(LKey.GetEncoded());
  except
    // A refused seed is this implementation's answer to a valid vector, so the
    // case fails and the remaining ones still run.
    on E: Exception do
    begin
      LPk := '';
      LSk := '';
    end;
  end;
  Result := TJSONObject.Create;
  Result.Add('tcId', ATest.Get('tcId', 0));
  Result.Add('pk', LPk);
  Result.Add('sk', LSk);
end;

function AnswerSigGen(const AParameters: IMlDsaParameters; const AGroup, ATest: TJSONObject): TJSONObject;
var
  LSignature: TCryptoLibByteArray;
  LRnd: TCryptoLibByteArray;
  LDeterministic, LInternal, LPreHash: Boolean;
  LHex: String;
  LMPrime: TCryptoLibByteArray;
begin
  LDeterministic := GetBool(AGroup, 'deterministic', True);
  LInternal := GetStr(AGroup, 'signatureInterface', 'external') = 'internal';
  LPreHash := (not LInternal)
    and (GetStr(AGroup, 'preHash', 'pure') = 'preHash');
  if LDeterministic then
    LRnd := Zeros(RND_SIZE)
  else
    LRnd := DecodeHex(GetStr(ATest, 'rnd', ''));
  // Prepared before the guard below: a pre-hash fault is this driver's, and
  // must not be recorded as the implementation refusing to sign.
  if LPreHash then
    LMPrime := PreHash(GetStr(ATest, 'hashAlg', ''),
      DecodeHex(GetStr(ATest, 'context', '')),
      DecodeHex(GetStr(ATest, 'message', '')));
  LHex := '';
  try
    if LPreHash then
      LSignature := SignInternal(AParameters,
        DecodeHex(GetStr(ATest, 'sk', '')), LMPrime, LRnd)
    else if LInternal then
      LSignature := SignInternal(AParameters, DecodeHex(GetStr(ATest, 'sk', '')),
        DecodeHex(GetStr(ATest, 'message', '')), LRnd)
    else
      LSignature := SignExternal(AParameters, DecodeHex(GetStr(ATest, 'sk', '')),
        DecodeHex(GetStr(ATest, 'message', '')), DecodeHex(GetStr(ATest, 'context', '')),
        LRnd, LDeterministic);
    LHex := EncodeHex(LSignature);
  except
    // A randomness shortfall is this driver's fault, so it must escape rather
    // than be recorded as the implementation's answer.
    on E: EFixedRandomExhausted do
      raise;
    on E: Exception do
      LHex := '';
  end;
  Result := TJSONObject.Create;
  Result.Add('tcId', ATest.Get('tcId', 0));
  Result.Add('signature', LHex);
end;

function AnswerSigVer(const AParameters: IMlDsaParameters; const AGroup, ATest: TJSONObject): TJSONObject;
var
  LPassed, LInternal, LPreHash: Boolean;
  LMPrime: TCryptoLibByteArray;
begin
  LInternal := GetStr(AGroup, 'signatureInterface', 'external') = 'internal';
  LPreHash := (not LInternal)
    and (GetStr(AGroup, 'preHash', 'pure') = 'preHash');
  if LPreHash then
    LMPrime := PreHash(GetStr(ATest, 'hashAlg', ''),
      DecodeHex(GetStr(ATest, 'context', '')),
      DecodeHex(GetStr(ATest, 'message', '')));
  LPassed := False;
  try
    if LPreHash then
      LPassed := VerifyInternal(AParameters, DecodeHex(GetStr(ATest, 'pk', '')),
        LMPrime, DecodeHex(GetStr(ATest, 'signature', '')))
    else if LInternal then
      LPassed := VerifyInternal(AParameters, DecodeHex(GetStr(ATest, 'pk', '')),
        DecodeHex(GetStr(ATest, 'message', '')), DecodeHex(GetStr(ATest, 'signature', '')))
    else
      LPassed := VerifyExternal(AParameters, DecodeHex(GetStr(ATest, 'pk', '')),
        DecodeHex(GetStr(ATest, 'message', '')), DecodeHex(GetStr(ATest, 'context', '')),
        DecodeHex(GetStr(ATest, 'signature', '')));
  except
    // A key or signature this implementation rejects is exactly the "false"
    // ACVP expects of a case that must not verify.
    on E: Exception do
      LPassed := False;
  end;
  Result := TJSONObject.Create;
  Result.Add('tcId', ATest.Get('tcId', 0));
  Result.Add('testPassed', LPassed);
end;

procedure Run(const AMode, APromptPath: String);
var
  LText: TStringList;
  LPrompt, LResponse, LGroup, LOutGroup: TJSONObject;
  LGroups, LTests, LOutGroups, LOutTests: TJSONArray;
  LGI, LTI: Int32;
  LParameters: IMlDsaParameters;
begin
  LText := TStringList.Create;
  try
    LText.LoadFromFile(APromptPath);
    LPrompt := GetJSON(LText.Text) as TJSONObject;
  finally
    LText.Free;
  end;
  LOutGroups := TJSONArray.Create;
  LGroups := LPrompt.Arrays['testGroups'];
  for LGI := 0 to LGroups.Count - 1 do
  begin
    LGroup := LGroups.Objects[LGI];
    LParameters := ParametersFor(GetStr(LGroup, 'parameterSet', ''));
    LOutTests := TJSONArray.Create;
    LTests := LGroup.Arrays['tests'];
    for LTI := 0 to LTests.Count - 1 do
    begin
      if AMode = 'keygen' then
        LOutTests.Add(AnswerKeyGen(LParameters, LTests.Objects[LTI]))
      else if AMode = 'siggen' then
        LOutTests.Add(AnswerSigGen(LParameters, LGroup, LTests.Objects[LTI]))
      else if AMode = 'sigver' then
        LOutTests.Add(AnswerSigVer(LParameters, LGroup, LTests.Objects[LTI]))
      else
        raise Exception.CreateFmt('unknown mode %s', [AMode]);
    end;
    LOutGroup := TJSONObject.Create;
    LOutGroup.Add('tgId', LGroup.Get('tgId', 0));
    LOutGroup.Add('tests', LOutTests);
    LOutGroups.Add(LOutGroup);
  end;
  LResponse := TJSONObject.Create;
  LResponse.Add('testGroups', LOutGroups);
  WriteLn(LResponse.AsJSON);
end;

begin
  if ParamCount < 2 then
  begin
    WriteLn(StdErr, 'usage: mldsa_acvp <keygen|siggen|sigver> <prompt.json>');
    Halt(2);
  end;
  Run(ParamStr(1), ParamStr(2));
end.
