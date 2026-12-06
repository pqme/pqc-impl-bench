import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStreamReader;
import java.security.Key;
import java.security.MessageDigest;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.SecureRandom;
import java.security.SignatureException;
import java.security.spec.EncodedKeySpec;
import java.security.spec.NamedParameterSpec;
import java.util.HexFormat;
import sun.security.provider.ML_DSA;
import sun.security.provider.SHA3;

/**
 * Line-protocol helper for the JDK ML-DSA ACVP adapter. Byte strings are hex,
 * with "-" for empty; replies start with OK or ERR.
 *
 * <pre>
 *   PREHASH hash context message -> OK mprime
 *   KEYGEN set seed              -> OK pk sk
 *   SIGN set sk mprime rnd       -> OK signature
 *   VERIFY set pk mprime sig     -> OK 0|1
 * </pre>
 *
 * Key generation uses the public JCA API. Signing and verification call
 * ML_DSA.signInternal and verifyInternal on M', which the adapter builds: the
 * JCA Signature always signs with an empty context string.
 */
public final class MlDsaHelper {
    private static final String ALGORITHM = "ML-DSA";
    private static final HexFormat HEX = HexFormat.of();

    public static void main(String[] args) throws Exception {
        var in = new BufferedReader(new InputStreamReader(System.in));
        for (String line; (line = in.readLine()) != null; ) {
            if (line.isBlank()) {
                continue;
            }
            String[] words = line.trim().split(" ");
            String reply;
            try {
                reply = handle(words);
            } catch (Exception e) {
                reply = "ERR " + words[0] + " " + String.valueOf(e).replace('\n', ' ');
            }
            System.out.println(reply);
            System.out.flush();
        }
    }

    private static String handle(String[] w) throws Exception {
        switch (w[0]) {
            case "PREHASH":
                return ok(preHash(w[1], bytes(w[2]), bytes(w[3])));
            case "KEYGEN": {
                KeyPairGenerator generator = KeyPairGenerator.getInstance(ALGORITHM);
                generator.initialize(new NamedParameterSpec(w[1]), new FixedRandom(bytes(w[2])));
                KeyPair pair = generator.generateKeyPair();
                KeyFactory factory = KeyFactory.getInstance(ALGORITHM);
                return ok(raw(factory, pair.getPublic()), raw(factory, pair.getPrivate()));
            }
            case "SIGN": {
                ML_DSA dsa = new ML_DSA(level(w[1]));
                return ok(dsa.sigEncode(dsa.signInternal(bytes(w[3]), bytes(w[4]), bytes(w[2]))));
            }
            case "VERIFY": {
                ML_DSA dsa = new ML_DSA(level(w[1]));
                try {
                    return verdict(dsa.verifyInternal(bytes(w[2]), bytes(w[3]), bytes(w[4])));
                } catch (SignatureException e) {
                    // A signature that does not even decode is a rejected signature.
                    return verdict(false);
                }
            }
            default:
                throw new IllegalArgumentException("unknown request");
        }
    }

    /** FIPS 204 Algorithms 4/5: prepare M' without implementing ML-DSA itself.
     * SHA2/SHA3 and SHAKE helpers already exist in the base JDK. No additional
     * ML-DSA entry points beyond the enforced instance interface are needed.
     */
    private static byte[] preHash(String hash, byte[] context, byte[] message)
            throws Exception {
        if (context.length > 255) {
            throw new IllegalArgumentException("context exceeds 255 bytes");
        }
        int oid = switch (hash) {
            case "SHA2-256" -> 1;
            case "SHA2-384" -> 2;
            case "SHA2-512" -> 3;
            case "SHA2-224" -> 4;
            case "SHA2-512/224" -> 5;
            case "SHA2-512/256" -> 6;
            case "SHA3-224" -> 7;
            case "SHA3-256" -> 8;
            case "SHA3-384" -> 9;
            case "SHA3-512" -> 10;
            case "SHAKE-128" -> 11;
            case "SHAKE-256" -> 12;
            default -> throw new IllegalArgumentException("unsupported hashAlg " + hash);
        };
        byte[] digest;
        if (oid == 11 || oid == 12) {
            SHA3.SHA3XOF xof = oid == 11 ? new SHA3.SHAKE128(0) : new SHA3.SHAKE256(0);
            xof.update(message);
            digest = xof.squeeze(oid == 11 ? 32 : 64);
        } else {
            String name = hash.startsWith("SHA2-") ? hash.replace("SHA2-", "SHA-") : hash;
            digest = MessageDigest.getInstance(name).digest(message);
        }
        var out = new ByteArrayOutputStream();
        out.write(1); // HashML-DSA domain, distinct from pure ML-DSA's zero.
        out.write(context.length);
        out.writeBytes(context);
        out.writeBytes(HEX.parseHex("06096086480165030402")); // DER 2.16.840.1.101.3.4.2.n
        out.write(oid);
        out.writeBytes(digest);
        return out.toByteArray();
    }

    /** The ML_DSA constructor's security-level codes for each parameter set. */
    private static int level(String parameterSet) {
        switch (parameterSet) {
            case "ML-DSA-44":
                return 2;
            case "ML-DSA-65":
                return 3;
            case "ML-DSA-87":
                return 5;
            default:
                throw new IllegalArgumentException("unknown parameterSet " + parameterSet);
        }
    }

    private static byte[] raw(KeyFactory factory, Key key) throws Exception {
        return factory.getKeySpec(key, EncodedKeySpec.class).getEncoded();
    }

    private static byte[] bytes(String hex) {
        return hex.equals("-") ? new byte[0] : HEX.parseHex(hex);
    }

    private static String ok(byte[]... values) {
        var reply = new StringBuilder("OK");
        for (byte[] value : values) {
            reply.append(' ').append(HEX.formatHex(value));
        }
        return reply.toString();
    }

    private static String verdict(boolean passed) {
        return passed ? "OK 1" : "OK 0";
    }

    /** Serves ACVP's bytes in order and refuses to invent more. */
    private static final class FixedRandom extends SecureRandom {
        private final byte[] data;
        private int position;

        FixedRandom(byte[]... parts) {
            var out = new ByteArrayOutputStream();
            for (byte[] part : parts) {
                out.writeBytes(part);
            }
            data = out.toByteArray();
        }

        @Override
        public void nextBytes(byte[] bytes) {
            if (position + bytes.length > data.length) {
                throw new IllegalStateException("implementation drew more randomness than ACVP supplied");
            }
            System.arraycopy(data, position, bytes, 0, bytes.length);
            position += bytes.length;
        }
    }
}
