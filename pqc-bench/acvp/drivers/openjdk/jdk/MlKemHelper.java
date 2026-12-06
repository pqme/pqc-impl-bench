import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStreamReader;
import java.security.InvalidKeyException;
import java.security.Key;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.NoSuchAlgorithmException;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.SecureRandom;
import java.security.spec.EncodedKeySpec;
import java.security.spec.NamedParameterSpec;
import java.util.HexFormat;
import javax.crypto.KEM;

/**
 * Line-protocol helper for the JDK ML-KEM ACVP adapter. It uses only public
 * JCA APIs. Byte strings are hex; replies start with OK or ERR.
 *
 * <pre>
 *   AVAIL                    -> OK 0|1
 *   KEYGEN set d z           -> OK ek dk
 *   ENCAP set ek m           -> OK c k
 *   DECAP set dk c           -> OK k
 *   DECAP_SEED set d z c     -> OK k
 *   EKCHECK set ek           -> OK 0|1
 *   DKCHECK set dk           -> OK 0|1
 * </pre>
 */
public final class MlKemHelper {
    private static final String ALGORITHM = "ML-KEM";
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
            case "AVAIL":
                try {
                    KEM.getInstance(ALGORITHM);
                    return "OK 1";
                } catch (NoSuchAlgorithmException e) {
                    return "OK 0";
                }
            case "KEYGEN": {
                KeyPair pair = generate(w[1], bytes(w[2]), bytes(w[3]));
                KeyFactory factory = KeyFactory.getInstance(ALGORITHM);
                return ok(raw(factory, pair.getPublic()), raw(factory, pair.getPrivate()));
            }
            case "ENCAP": {
                var result = KEM.getInstance(ALGORITHM)
                        .newEncapsulator(new RawPublicKey(w[1], bytes(w[2])),
                                new FixedRandom(bytes(w[3])))
                        .encapsulate();
                return ok(result.encapsulation(), result.key().getEncoded());
            }
            case "DECAP":
                return ok(decapsulate(new RawPrivateKey(w[1], bytes(w[2])), bytes(w[3])));
            case "DECAP_SEED": {
                KeyPair pair = generate(w[1], bytes(w[2]), bytes(w[3]));
                return ok(decapsulate(pair.getPrivate(), bytes(w[4])));
            }
            case "EKCHECK":
                try {
                    KEM.getInstance(ALGORITHM).newEncapsulator(new RawPublicKey(w[1], bytes(w[2])));
                    return "OK 1";
                } catch (InvalidKeyException e) {
                    return "OK 0";
                }
            case "DKCHECK":
                try {
                    KEM.getInstance(ALGORITHM).newDecapsulator(new RawPrivateKey(w[1], bytes(w[2])));
                    return "OK 1";
                } catch (InvalidKeyException e) {
                    return "OK 0";
                }
            default:
                throw new IllegalArgumentException("unknown request");
        }
    }

    private static KeyPair generate(String parameterSet, byte[] d, byte[] z) throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance(ALGORITHM);
        generator.initialize(new NamedParameterSpec(parameterSet), new FixedRandom(d, z));
        return generator.generateKeyPair();
    }

    private static byte[] decapsulate(PrivateKey key, byte[] ciphertext) throws Exception {
        return KEM.getInstance(ALGORITHM).newDecapsulator(key).decapsulate(ciphertext).getEncoded();
    }

    private static byte[] raw(KeyFactory factory, Key key) throws Exception {
        return factory.getKeySpec(key, EncodedKeySpec.class).getEncoded();
    }

    private static byte[] bytes(String hex) {
        return HEX.parseHex(hex);
    }

    private static String ok(byte[]... values) {
        var reply = new StringBuilder("OK");
        for (byte[] value : values) {
            reply.append(' ').append(HEX.formatHex(value));
        }
        return reply.toString();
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

    /** Raw FIPS 203 key bytes; the provider translates keys whose format is "RAW". */
    private abstract static class RawKey implements Key {
        private final String algorithm;
        private final byte[] encoded;

        RawKey(String algorithm, byte[] encoded) {
            this.algorithm = algorithm;
            this.encoded = encoded;
        }

        @Override
        public String getAlgorithm() {
            return algorithm;
        }

        @Override
        public String getFormat() {
            return "RAW";
        }

        @Override
        public byte[] getEncoded() {
            return encoded.clone();
        }
    }

    private static final class RawPublicKey extends RawKey implements PublicKey {
        RawPublicKey(String algorithm, byte[] encoded) {
            super(algorithm, encoded);
        }
    }

    private static final class RawPrivateKey extends RawKey implements PrivateKey {
        RawPrivateKey(String algorithm, byte[] encoded) {
            super(algorithm, encoded);
        }
    }
}
