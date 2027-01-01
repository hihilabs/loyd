package xyz.hihilabs.own;

import com.google.crypto.tink.HybridDecrypt;
import com.google.crypto.tink.HybridEncrypt;
import com.google.crypto.tink.InsecureSecretKeyAccess;
import com.google.crypto.tink.KeysetHandle;
import com.google.crypto.tink.RegistryConfiguration;
import com.google.crypto.tink.hybrid.HpkeParameters;
import com.google.crypto.tink.hybrid.HpkePrivateKey;
import com.google.crypto.tink.hybrid.HpkePublicKey;
import com.google.crypto.tink.hybrid.HybridConfig;
import com.google.crypto.tink.subtle.Ed25519Sign;
import com.google.crypto.tink.subtle.Ed25519Verify;
import com.google.crypto.tink.subtle.Hkdf;
import com.google.crypto.tink.subtle.X25519;
import com.google.crypto.tink.util.Bytes;
import com.google.crypto.tink.util.SecretBytes;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Base64;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** The locked boards' sealing, as LOCKED_BOARDS.md (the server's contract) spells it. No Android here. */
final class Crypto {
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final String B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

    static byte[] utf8(String s) { return s.getBytes(StandardCharsets.UTF_8); }
    static String b64(byte[] b) { return Base64.getEncoder().encodeToString(b); }
    static byte[] unb64(String s) { return Base64.getDecoder().decode(s); }

    static byte[] random(int n) {
        byte[] b = new byte[n];
        RANDOM.nextBytes(b);
        return b;
    }

    static byte[] join(byte[] a, byte[] b) {
        byte[] out = Arrays.copyOf(a, a.length + b.length);
        System.arraycopy(b, 0, out, a.length, b.length);
        return out;
    }

    // ---- AES-256-GCM: nonce(12) || ciphertext and tag
    static byte[] seal(byte[] key, byte[] plain, String aad) throws GeneralSecurityException {
        byte[] nonce = random(12);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, nonce));
        c.updateAAD(utf8(aad));
        return join(nonce, c.doFinal(plain));
    }

    static byte[] open(byte[] key, byte[] data, String aad) throws GeneralSecurityException {
        if (data.length < 28) throw new GeneralSecurityException("too short");
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, data, 0, 12));
        c.updateAAD(utf8(aad));
        return c.doFinal(data, 12, data.length - 12);
    }

    // ---- identity: an X25519 pair to receive keys, an Ed25519 pair to sign them
    static byte[] newEncPrivate() { return X25519.generatePrivateKey(); }

    static byte[] encPublic(byte[] priv) throws GeneralSecurityException { return X25519.publicFromPrivate(priv); }

    static byte[] newSignPrivate() { return random(32); }

    static byte[] signPublic(byte[] seed) throws GeneralSecurityException {
        return Ed25519Sign.KeyPair.newKeyPairFromSeed(seed).getPublicKey();
    }

    static byte[] sign(byte[] seed, byte[] message) throws GeneralSecurityException {
        return new Ed25519Sign(seed).sign(message);
    }

    static boolean verify(byte[] pub, byte[] signature, byte[] message) {
        try {
            new Ed25519Verify(pub).verify(signature, message);
            return true;
        } catch (GeneralSecurityException | IllegalArgumentException e) {
            return false;
        }
    }

    // ---- HPKE (RFC 9180) base mode: enc(32) || ct
    private static HpkeParameters hpke() throws GeneralSecurityException {
        HybridConfig.register();
        return HpkeParameters.builder()
                .setKemId(HpkeParameters.KemId.DHKEM_X25519_HKDF_SHA256)
                .setKdfId(HpkeParameters.KdfId.HKDF_SHA256)
                .setAeadId(HpkeParameters.AeadId.AES_256_GCM)
                .setVariant(HpkeParameters.Variant.NO_PREFIX)
                .build();
    }

    static byte[] hpkeSeal(byte[] recipientPublic, byte[] plain, byte[] info) throws GeneralSecurityException {
        HpkePublicKey pub = HpkePublicKey.create(hpke(), Bytes.copyFrom(recipientPublic), null);
        KeysetHandle h = KeysetHandle.newBuilder()
                .addEntry(KeysetHandle.importKey(pub).withRandomId().makePrimary()).build();
        return h.getPrimitive(RegistryConfiguration.get(), HybridEncrypt.class).encrypt(plain, info);
    }

    static byte[] hpkeOpen(byte[] priv, byte[] sealed, byte[] info) throws GeneralSecurityException {
        HpkePublicKey pub = HpkePublicKey.create(hpke(), Bytes.copyFrom(encPublic(priv)), null);
        HpkePrivateKey key = HpkePrivateKey.create(pub, SecretBytes.copyFrom(priv, InsecureSecretKeyAccess.get()));
        KeysetHandle h = KeysetHandle.newBuilder()
                .addEntry(KeysetHandle.importKey(key).withRandomId().makePrimary()).build();
        return h.getPrimitive(RegistryConfiguration.get(), HybridDecrypt.class).decrypt(sealed, info);
    }

    // ---- the person's fingerprint and recovery code
    static String fingerprint(byte[] encPublic, byte[] signPublic) throws GeneralSecurityException {
        byte[] d = MessageDigest.getInstance("SHA-256").digest(join(encPublic, signPublic));
        StringBuilder s = new StringBuilder();
        for (byte b : d) s.append(String.format("%02x", b & 0xff));
        return s.toString();
    }

    static byte[] recoveryKey(byte[] code) throws GeneralSecurityException {
        return Hkdf.computeHkdf("HMACSHA256", code, utf8("hihi-locked-v1"), utf8("recovery"), 32);
    }

    // ---- invites by text: one secret in the link, two keys made from it. The server gets a hash of the
    // first (it lets a phone pair once); only the inviter's phone can check the second (the proof).
    static String inviteAuth(byte[] secret) throws GeneralSecurityException {
        return hex(Hkdf.computeHkdf("HMACSHA256", secret, utf8("hihi-locked-v1"), utf8("invite-auth"), 32));
    }

    static String sha256hex(byte[] data) throws GeneralSecurityException {
        return hex(MessageDigest.getInstance("SHA-256").digest(data));
    }

    static String sha256hex(String text) throws GeneralSecurityException {
        return hex(MessageDigest.getInstance("SHA-256").digest(utf8(text)));
    }

    /** What the invited phone sends: its person id and public keys, bound to the link's secret. */
    static String inviteProof(byte[] secret, String personId, String encPublic, String signPublic) throws GeneralSecurityException {
        byte[] key = Hkdf.computeHkdf("HMACSHA256", secret, utf8("hihi-locked-v1"), utf8("invite-proof"), 32);
        javax.crypto.Mac mac = javax.crypto.Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        return b64(mac.doFinal(utf8("hihi-locked-v1|invite|" + personId + "|" + encPublic + "|" + signPublic)));
    }

    static String hex(byte[] d) {
        StringBuilder s = new StringBuilder();
        for (byte b : d) s.append(String.format("%02x", b & 0xff));
        return s.toString();
    }

    static String b64url(byte[] b) { return Base64.getUrlEncoder().withoutPadding().encodeToString(b); }
    static byte[] unb64url(String s) { return Base64.getUrlDecoder().decode(s); }

    static String base32(byte[] data) {
        StringBuilder out = new StringBuilder();
        int bits = 0, have = 0;
        for (byte b : data) {
            bits = (bits << 8) | (b & 0xff);
            have += 8;
            while (have >= 5) {
                have -= 5;
                out.append(B32.charAt((bits >> have) & 31));
            }
        }
        if (have > 0) out.append(B32.charAt((bits << (5 - have)) & 31));
        return out.toString();
    }

    /** The typed recovery code back to its bytes; spaces and dashes are ignored. Null if it isn't one. */
    static byte[] unbase32(String typed) {
        String s = typed.toUpperCase(java.util.Locale.ROOT).replaceAll("[\\s-]", "");
        if (s.length() != 32) return null;
        byte[] out = new byte[20];
        int bits = 0, have = 0, at = 0;
        for (char ch : s.toCharArray()) {
            int v = B32.indexOf(ch);
            if (v < 0) return null;
            bits = (bits << 5) | v;
            have += 5;
            if (have >= 8) {
                have -= 8;
                out[at++] = (byte) (bits >> have);
            }
        }
        return out;
    }
}
