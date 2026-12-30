package xyz.hihilabs.own;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** One file in the app's private storage, sealed by a key that never leaves the Android Keystore. */
final class Vault implements Locked.Store {
    private static final String ALIAS = "hihi-vault";
    private final File file;

    Vault(Context context, String name) { file = new File(context.getFilesDir(), name); }

    private static SecretKey key() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        SecretKey k = (SecretKey) ks.getKey(ALIAS, null);
        if (k != null) return k;
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build());
        return g.generateKey();
    }

    @Override
    public String load() throws Exception {
        if (!file.exists()) return null;
        byte[] all = Files.readAllBytes(file.toPath());
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, all, 0, 12));
        return new String(c.doFinal(all, 12, all.length - 12), StandardCharsets.UTF_8);
    }

    @Override
    public void save(String state) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, key());
        byte[] sealed = c.doFinal(state.getBytes(StandardCharsets.UTF_8));
        File next = new File(file.getPath() + ".new");
        try (FileOutputStream out = new FileOutputStream(next)) {
            out.write(c.getIV());
            out.write(sealed);
            out.getFD().sync();
        }
        if (!next.renameTo(file)) throw new IOException("couldn't save");
    }
}
