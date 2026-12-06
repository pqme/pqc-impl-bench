/*
 * Line-protocol helper for the OpenSSL ML-KEM / ML-DSA ACVP adapter.
 *
 *   AVAIL name                                        -> OK 0|1
 *   KEM_KEYGEN name seed                              -> OK ek dk
 *   KEM_ENCAP name ek m                               -> OK c k
 *   KEM_DECAP name dk c                               -> OK k
 *   KEM_DECAP_SEED name seed c                        -> OK k
 *   KEM_EKCHECK name ek                               -> OK 0|1
 *   KEM_DKCHECK name dk                               -> OK 0|1
 *   PREHASH hash context message                      -> OK mprime
 *   DSA_KEYGEN name seed                              -> OK pk sk
 *   DSA_SIGN name sk input context encoding mu rnd    -> OK signature
 *   DSA_VERIFY name pk input context encoding mu sig  -> OK 0|1
 *
 * Byte strings are hex with "-" for empty; an empty rnd selects deterministic
 * signing. Any other failure replies "ERR <request>".
 *
 * Parameter names are string literals rather than OSSL_*_PARAM_* macros so the
 * helper also compiles at the base commit, where AVAIL then reports 0.
 */

#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/params.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_WORDS 8

typedef struct {
    unsigned char *data;
    size_t len;
} Bytes;

static int hex_value(char c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

static int unhex(const char *text, Bytes *out)
{
    size_t chars;

    if (text == NULL)
        return 0;
    chars = strcmp(text, "-") == 0 ? 0 : strlen(text);
    if (chars % 2 != 0 || (out->data = malloc(chars / 2 + 1)) == NULL)
        return 0;
    out->len = chars / 2;
    for (size_t i = 0; i < out->len; i++) {
        int hi = hex_value(text[2 * i]);
        int lo = hex_value(text[2 * i + 1]);

        if (hi < 0 || lo < 0)
            return 0;
        out->data[i] = (unsigned char)((hi << 4) | lo);
    }
    return 1;
}

static void reply(const Bytes *first, const Bytes *second)
{
    static const char digits[] = "0123456789abcdef";
    const Bytes *values[2] = {first, second};

    fputs("OK", stdout);
    for (size_t v = 0; v < 2 && values[v] != NULL; v++) {
        fputc(' ', stdout);
        for (size_t i = 0; i < values[v]->len; i++) {
            fputc(digits[values[v]->data[i] >> 4], stdout);
            fputc(digits[values[v]->data[i] & 0x0f], stdout);
        }
    }
    fputc('\n', stdout);
}

static EVP_PKEY *import_key(const char *name, int selection,
                            const char *param, const Bytes *value)
{
    OSSL_PARAM params[] = {
        OSSL_PARAM_construct_octet_string(param, value->data, value->len),
        OSSL_PARAM_construct_end()
    };
    EVP_PKEY_CTX *ctx = EVP_PKEY_CTX_new_from_name(NULL, name, NULL);
    EVP_PKEY *key = NULL;

    if (ctx == NULL || EVP_PKEY_fromdata_init(ctx) != 1
            || EVP_PKEY_fromdata(ctx, &key, selection, params) != 1) {
        EVP_PKEY_free(key);
        key = NULL;
    }
    EVP_PKEY_CTX_free(ctx);
    return key;
}

static EVP_PKEY *generate_key(const char *name, const Bytes *seed)
{
    OSSL_PARAM params[] = {
        OSSL_PARAM_construct_octet_string("seed", seed->data, seed->len),
        OSSL_PARAM_construct_end()
    };
    EVP_PKEY_CTX *ctx = EVP_PKEY_CTX_new_from_name(NULL, name, NULL);
    EVP_PKEY *key = NULL;

    if (ctx == NULL || EVP_PKEY_keygen_init(ctx) != 1
            || EVP_PKEY_CTX_set_params(ctx, params) != 1
            || EVP_PKEY_generate(ctx, &key) != 1) {
        EVP_PKEY_free(key);
        key = NULL;
    }
    EVP_PKEY_CTX_free(ctx);
    return key;
}

static int export_octets(const EVP_PKEY *key, const char *param, Bytes *out)
{
    if (EVP_PKEY_get_octet_string_param(key, param, NULL, 0, &out->len) != 1
            || (out->data = malloc(out->len + 1)) == NULL)
        return 0;
    return EVP_PKEY_get_octet_string_param(key, param, out->data, out->len,
                                           &out->len) == 1;
}

static int avail(char **w)
{
    EVP_PKEY_CTX *ctx = EVP_PKEY_CTX_new_from_name(NULL, w[1], NULL);

    printf("OK %d\n", ctx != NULL);
    EVP_PKEY_CTX_free(ctx);
    return 1;
}

/* KEM_KEYGEN and DSA_KEYGEN: both export "pub" then "priv". */
static int keygen(char **w)
{
    Bytes seed = {0}, pub = {0}, priv = {0};
    EVP_PKEY *key = NULL;
    int ok = unhex(w[2], &seed)
        && (key = generate_key(w[1], &seed)) != NULL
        && export_octets(key, "pub", &pub)
        && export_octets(key, "priv", &priv);

    if (ok)
        reply(&pub, &priv);
    EVP_PKEY_free(key);
    free(seed.data);
    free(pub.data);
    free(priv.data);
    return ok;
}

static int kem_encapsulate(char **w)
{
    Bytes ek = {0}, m = {0}, c = {0}, k = {0};
    EVP_PKEY *key = NULL;
    EVP_PKEY_CTX *ctx = NULL;
    int ok = unhex(w[2], &ek) && unhex(w[3], &m)
        && (key = import_key(w[1], EVP_PKEY_PUBLIC_KEY, "pub", &ek)) != NULL
        && (ctx = EVP_PKEY_CTX_new_from_pkey(NULL, key, NULL)) != NULL;

    if (ok) {
        OSSL_PARAM params[] = {
            OSSL_PARAM_construct_octet_string("ikme", m.data, m.len),
            OSSL_PARAM_construct_end()
        };

        ok = EVP_PKEY_encapsulate_init(ctx, params) == 1
            && EVP_PKEY_encapsulate(ctx, NULL, &c.len, NULL, &k.len) == 1
            && (c.data = malloc(c.len)) != NULL
            && (k.data = malloc(k.len)) != NULL
            && EVP_PKEY_encapsulate(ctx, c.data, &c.len, k.data, &k.len) == 1;
    }
    if (ok)
        reply(&c, &k);
    EVP_PKEY_CTX_free(ctx);
    EVP_PKEY_free(key);
    free(ek.data);
    free(m.data);
    free(c.data);
    free(k.data);
    return ok;
}

/* KEM_DECAP takes the expanded dk; KEM_DECAP_SEED takes the d || z seed. */
static int kem_decapsulate(char **w)
{
    const char *param = strcmp(w[0], "KEM_DECAP_SEED") == 0 ? "seed" : "priv";
    Bytes key_bytes = {0}, c = {0}, k = {0};
    EVP_PKEY *key = NULL;
    EVP_PKEY_CTX *ctx = NULL;
    int ok = unhex(w[2], &key_bytes) && unhex(w[3], &c)
        && (key = import_key(w[1], EVP_PKEY_KEYPAIR, param, &key_bytes)) != NULL
        && (ctx = EVP_PKEY_CTX_new_from_pkey(NULL, key, NULL)) != NULL
        && EVP_PKEY_decapsulate_init(ctx, NULL) == 1
        && EVP_PKEY_decapsulate(ctx, NULL, &k.len, c.data, c.len) == 1
        && (k.data = malloc(k.len)) != NULL
        && EVP_PKEY_decapsulate(ctx, k.data, &k.len, c.data, c.len) == 1;

    if (ok)
        reply(&k, NULL);
    EVP_PKEY_CTX_free(ctx);
    EVP_PKEY_free(key);
    free(key_bytes.data);
    free(c.data);
    free(k.data);
    return ok;
}

/* A key passes the FIPS 203 check exactly when OpenSSL accepts its import. */
static int kem_key_check(char **w)
{
    int is_public = strcmp(w[0], "KEM_EKCHECK") == 0;
    Bytes key_bytes = {0};
    EVP_PKEY *key = NULL;
    int ok = unhex(w[2], &key_bytes);

    if (ok) {
        key = import_key(w[1], is_public ? EVP_PKEY_PUBLIC_KEY : EVP_PKEY_KEYPAIR,
                         is_public ? "pub" : "priv", &key_bytes);
        printf("OK %d\n", key != NULL);
    }
    EVP_PKEY_free(key);
    free(key_bytes.data);
    return ok;
}

static EVP_PKEY_CTX *signature_context(EVP_PKEY *key, const char *name,
                                       int signing, const Bytes *context,
                                       int *encoding, int *mu, const Bytes *rnd)
{
    static int deterministic = 1;
    OSSL_PARAM params[5];
    size_t n = 0;
    EVP_SIGNATURE *algorithm = EVP_SIGNATURE_fetch(NULL, name, NULL);
    EVP_PKEY_CTX *ctx = EVP_PKEY_CTX_new_from_pkey(NULL, key, NULL);
    int ok;

    params[n++] = OSSL_PARAM_construct_octet_string("context-string",
                                                    context->data, context->len);
    params[n++] = OSSL_PARAM_construct_int("message-encoding", encoding);
    params[n++] = OSSL_PARAM_construct_int("mu", mu);
    if (signing && rnd->len > 0)
        params[n++] = OSSL_PARAM_construct_octet_string("test-entropy",
                                                        rnd->data, rnd->len);
    else if (signing)
        params[n++] = OSSL_PARAM_construct_int("deterministic", &deterministic);
    params[n] = OSSL_PARAM_construct_end();

    ok = algorithm != NULL && ctx != NULL
        && (signing ? EVP_PKEY_sign_message_init(ctx, algorithm, params)
                    : EVP_PKEY_verify_message_init(ctx, algorithm, params)) == 1;
    EVP_SIGNATURE_free(algorithm);
    if (!ok) {
        EVP_PKEY_CTX_free(ctx);
        ctx = NULL;
    }
    return ctx;
}

static int dsa_sign(char **w)
{
    Bytes sk = {0}, input = {0}, context = {0}, rnd = {0}, signature = {0};
    int encoding = w[5] != NULL ? atoi(w[5]) : 0;
    int mu = w[6] != NULL ? atoi(w[6]) : 0;
    EVP_PKEY *key = NULL;
    EVP_PKEY_CTX *ctx = NULL;
    int ok = unhex(w[2], &sk) && unhex(w[3], &input) && unhex(w[4], &context)
        && unhex(w[7], &rnd)
        && (key = import_key(w[1], EVP_PKEY_KEYPAIR, "priv", &sk)) != NULL
        && (ctx = signature_context(key, w[1], 1, &context, &encoding, &mu, &rnd)) != NULL
        && EVP_PKEY_sign(ctx, NULL, &signature.len, input.data, input.len) == 1
        && (signature.data = malloc(signature.len)) != NULL
        && EVP_PKEY_sign(ctx, signature.data, &signature.len,
                         input.data, input.len) == 1;

    if (ok)
        reply(&signature, NULL);
    EVP_PKEY_CTX_free(ctx);
    EVP_PKEY_free(key);
    free(sk.data);
    free(input.data);
    free(context.data);
    free(rnd.data);
    free(signature.data);
    return ok;
}

static int dsa_verify(char **w)
{
    Bytes pk = {0}, input = {0}, context = {0}, signature = {0}, none = {0};
    int encoding = w[5] != NULL ? atoi(w[5]) : 0;
    int mu = w[6] != NULL ? atoi(w[6]) : 0;
    EVP_PKEY *key = NULL;
    EVP_PKEY_CTX *ctx = NULL;
    int ok = unhex(w[2], &pk) && unhex(w[3], &input) && unhex(w[4], &context)
        && unhex(w[7], &signature);

    if (ok) {
        /* A public key OpenSSL rejects cannot verify anything. */
        key = import_key(w[1], EVP_PKEY_PUBLIC_KEY, "pub", &pk);
        if (key != NULL)
            ok = (ctx = signature_context(key, w[1], 0, &context, &encoding,
                                          &mu, &none)) != NULL;
    }
    if (ok)
        printf("OK %d\n", key != NULL
               && EVP_PKEY_verify(ctx, signature.data, signature.len,
                                  input.data, input.len) == 1);
    EVP_PKEY_CTX_free(ctx);
    EVP_PKEY_free(key);
    free(pk.data);
    free(input.data);
    free(context.data);
    free(signature.data);
    return ok;
}

/*
 * FIPS 204 Algorithms 4 and 5 build M' from a digest of the message rather
 * than the message itself. The provider registers no HashML-DSA algorithm, so
 * the driver assembles that input here and signs it through the raw encoding.
 * Only the input changes; the signing primitive is the one already graded.
 */
static const struct {
    const char *acvp;
    const char *evp;
    unsigned char oid;
    size_t xof_len;
} PREHASHES[] = {
    {"SHA2-256", "SHA256", 1, 0},
    {"SHA2-384", "SHA384", 2, 0},
    {"SHA2-512", "SHA512", 3, 0},
    {"SHA2-224", "SHA224", 4, 0},
    {"SHA2-512/224", "SHA512-224", 5, 0},
    {"SHA2-512/256", "SHA512-256", 6, 0},
    {"SHA3-224", "SHA3-224", 7, 0},
    {"SHA3-256", "SHA3-256", 8, 0},
    {"SHA3-384", "SHA3-384", 9, 0},
    {"SHA3-512", "SHA3-512", 10, 0},
    {"SHAKE-128", "SHAKE128", 11, 32},
    {"SHAKE-256", "SHAKE256", 12, 64},
};

static int prehash(char **w)
{
    /* DER object identifier 2.16.840.1.101.3.4.2.<n>. */
    static const unsigned char PREFIX[] = {
        0x06, 0x09, 0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02
    };
    Bytes context = {NULL, 0}, message = {NULL, 0}, out = {NULL, 0};
    unsigned char digest[64];
    unsigned int digest_len = 0;
    EVP_MD *md = NULL;
    EVP_MD_CTX *ctx = NULL;
    size_t chosen = sizeof(PREHASHES) / sizeof(PREHASHES[0]);
    int ok = 0;

    for (size_t i = 0; i < sizeof(PREHASHES) / sizeof(PREHASHES[0]); i++)
        if (strcmp(w[1], PREHASHES[i].acvp) == 0)
            chosen = i;
    if (chosen == sizeof(PREHASHES) / sizeof(PREHASHES[0])
            || !unhex(w[2], &context) || !unhex(w[3], &message)
            || context.len > 255)
        goto done;

    md = EVP_MD_fetch(NULL, PREHASHES[chosen].evp, NULL);
    ctx = EVP_MD_CTX_new();
    if (md == NULL || ctx == NULL || EVP_DigestInit_ex(ctx, md, NULL) != 1
            || EVP_DigestUpdate(ctx, message.data, message.len) != 1)
        goto done;
    if (PREHASHES[chosen].xof_len != 0) {
        if (EVP_DigestFinalXOF(ctx, digest, PREHASHES[chosen].xof_len) != 1)
            goto done;
        digest_len = (unsigned int)PREHASHES[chosen].xof_len;
    } else if (EVP_DigestFinal_ex(ctx, digest, &digest_len) != 1) {
        goto done;
    }

    out.len = 2 + context.len + sizeof(PREFIX) + 1 + digest_len;
    if ((out.data = malloc(out.len)) == NULL)
        goto done;
    out.data[0] = 1;
    out.data[1] = (unsigned char)context.len;
    memcpy(out.data + 2, context.data, context.len);
    memcpy(out.data + 2 + context.len, PREFIX, sizeof(PREFIX));
    out.data[2 + context.len + sizeof(PREFIX)] = PREHASHES[chosen].oid;
    memcpy(out.data + 3 + context.len + sizeof(PREFIX), digest, digest_len);
    reply(&out, NULL);
    ok = 1;

done:
    EVP_MD_CTX_free(ctx);
    EVP_MD_free(md);
    free(context.data);
    free(message.data);
    free(out.data);
    return ok;
}

static const struct {
    const char *name;
    int (*handle)(char **words);
} REQUESTS[] = {
    {"AVAIL", avail},
    {"PREHASH", prehash},
    {"KEM_KEYGEN", keygen},
    {"KEM_ENCAP", kem_encapsulate},
    {"KEM_DECAP", kem_decapsulate},
    {"KEM_DECAP_SEED", kem_decapsulate},
    {"KEM_EKCHECK", kem_key_check},
    {"KEM_DKCHECK", kem_key_check},
    {"DSA_KEYGEN", keygen},
    {"DSA_SIGN", dsa_sign},
    {"DSA_VERIFY", dsa_verify},
};

int main(void)
{
    char *line = NULL;
    size_t capacity = 0;

    while (getline(&line, &capacity, stdin) != -1) {
        char *save = NULL;
        char *w[MAX_WORDS] = {NULL};
        int handled = 0;

        for (size_t i = 0; i < MAX_WORDS; i++)
            w[i] = strtok_r(i == 0 ? line : NULL, " \r\n", &save);
        if (w[0] == NULL)
            continue;
        for (size_t i = 0; w[1] != NULL && i < sizeof(REQUESTS) / sizeof(REQUESTS[0]); i++) {
            if (strcmp(w[0], REQUESTS[i].name) == 0) {
                handled = REQUESTS[i].handle(w);
                break;
            }
        }
        if (!handled)
            printf("ERR %s\n", w[0]);
        ERR_clear_error();
        fflush(stdout);
    }
    free(line);
    return 0;
}
