package xyz.hihilabs.own;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Map;

/** Plain HTTP for the board server and for your own Loyd. No redirects: a token stays where it was sent. */
final class Wire implements Locked.Http {
    @Override
    public Locked.Reply call(String method, String url, String token, String body) throws IOException {
        Map<String, String> headers = new java.util.HashMap<>();
        if (token != null && !token.isEmpty()) headers.put("Authorization", "Bearer " + token);
        return send(method, url, headers, body);
    }

    static Locked.Reply send(String method, String url, Map<String, String> headers, String body) throws IOException {
        return send(method, url, headers, body, 30000);
    }

    /** The same, for an answer that takes a while (Loyd's model looking at something). */
    static Locked.Reply send(String method, String url, Map<String, String> headers, String body, int wait) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        try {
            c.setRequestMethod(method);
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(10000);
            c.setReadTimeout(wait);
            for (Map.Entry<String, String> h : headers.entrySet()) c.setRequestProperty(h.getKey(), h.getValue());
            if (body != null) {
                c.setRequestProperty("Content-Type", "application/json");
                c.setDoOutput(true);
                try (OutputStream out = c.getOutputStream()) {
                    out.write(body.getBytes(StandardCharsets.UTF_8));
                }
            }
            int status = c.getResponseCode();
            InputStream in = status < 400 ? c.getInputStream() : c.getErrorStream();
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            if (in != null) {
                byte[] buf = new byte[8192];
                for (int n; (n = in.read(buf)) > 0; ) {
                    all.write(buf, 0, n);
                    if (all.size() > 80_000_000) throw new IOException("answer too big");
                }
                in.close();
            }
            return new Locked.Reply(status, new String(all.toByteArray(), StandardCharsets.UTF_8));
        } finally {
            c.disconnect();
        }
    }
}
