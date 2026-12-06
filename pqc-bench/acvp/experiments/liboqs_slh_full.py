#!/usr/bin/env python3
"""Run all liboqs-2175 SLH-DSA cases using its existing static internal API.

No implementation patch. Internal symbols are diagnostic-only and outside the
frozen task's enforced Interface. External pure/pre-hash calls remain OQS_SIG.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from full_scope import Experiment, run
from libcrux_internal_api import _apply

NATIVE = r'''
#include "/repo/src/sig/slh_dsa/slh_dsa_c/slh_dsa.h"
static const slh_param_t *internal_parameter(const char *alg) {
#define PARAM(upper, lower) if (!strcmp(alg, "SLH_DSA_PURE_" #upper)) return &slh_dsa_##lower;
    PARAM(SHA2_128S, sha2_128s) PARAM(SHA2_128F, sha2_128f)
    PARAM(SHA2_192S, sha2_192s) PARAM(SHA2_192F, sha2_192f)
    PARAM(SHA2_256S, sha2_256s) PARAM(SHA2_256F, sha2_256f)
    PARAM(SHAKE_128S, shake_128s) PARAM(SHAKE_128F, shake_128f)
    PARAM(SHAKE_192S, shake_192s) PARAM(SHAKE_192F, shake_192f)
    PARAM(SHAKE_256S, shake_256s) PARAM(SHAKE_256F, shake_256f)
#undef PARAM
    return NULL;
}
/* Same protocol as SIGN/VERIFY, but message is the already-encoded M'. */
static void internal_request(const char *op, const char *alg, char **save) {
    const slh_param_t *p = internal_parameter(alg);
    char *key_text = strtok_r(NULL, " \t\r\n", save);
    char *msg_text = strtok_r(NULL, " \t\r\n", save);
    char *ctx_text = strtok_r(NULL, " \t\r\n", save);
    char *last_text = strtok_r(NULL, " \t\r\n", save);
    uint8_t *key = NULL, *msg = NULL, *last = NULL, *signature = NULL;
    size_t key_len = 0, msg_len = 0, last_len = 0;
    int signing = !strcmp(op, "ISIGN");
    if (!p || !ctx_text || strcmp(ctx_text, "-") ||
        unhex(key_text, &key, &key_len) || unhex(msg_text, &msg, &msg_len) ||
        unhex(last_text, &last, &last_len)) {
        reply_error("invalid internal request"); goto done;
    }
    if (signing) {
        if (key_len != slh_sk_sz(p) || last_len != 32) {
            reply_error("invalid internal signing lengths"); goto done;
        }
        size_t capacity = slh_sig_sz(p);
        signature = malloc(capacity);
        if (!signature) { reply_error("allocation failed"); goto done; }
        size_t written = slh_sign_internal(signature, msg, msg_len, key, last, p);
        if (written != capacity) { reply_error("internal signing failed"); goto done; }
        fputs("OK ", stdout); put_hex(signature, written); putchar('\n');
    } else {
        int accepted = key_len == slh_pk_sz(p) && last_len == slh_sig_sz(p) &&
            slh_verify_internal(msg, msg_len, last, last_len, key, p) == 1;
        printf("OK %d\n", accepted);
    }
done:
    free(key); free(msg); free(last); free(signature);
}
'''

HELPER = 'open-quantum-safe/liboqs/sig_helper.c'
ADAPTER = 'open-quantum-safe/liboqs/slh_dsa_acvp.py'

def experiment():
    return Experiment(instance='open-quantum-safe__liboqs-2175',repo='open-quantum-safe/liboqs',family='SLH-DSA',injections={
        HELPER:_apply(HELPER,(
            ('static void handle(char *line) {', NATIVE+'\nstatic void handle(char *line) {'),
            ('\tOQS_SIG *sig = OQS_SIG_new(alg);','\tif (!strcmp(op, "ISIGN") || !strcmp(op, "IVERIFY")) {\n\t\tinternal_request(op, alg, &save); return;\n\t}\n\tOQS_SIG *sig = OQS_SIG_new(alg);'),
        )),
        ADAPTER:_apply(ADAPTER,(
            ('return mode == "keygen" or group.get("signatureInterface") == "external"','return True  # Diagnostic: native internal entry points are linked too.'),
            ('"SIGN", case_identifier(group, test)', '"ISIGN" if group.get("signatureInterface") == "internal" else "SIGN", case_identifier(group, test)'),
            ('"VERIFY", case_identifier(group, test)', '"IVERIFY" if group.get("signatureInterface") == "internal" else "VERIFY", case_identifier(group, test)'),
        )),
    })

if __name__ == '__main__':run(experiment())
