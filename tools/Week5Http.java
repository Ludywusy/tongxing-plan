import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.TimeZone;

/** 在测试模拟器中通过 Android HTTP 客户端跑合成房间请求。不安装 APK。 */
public final class Week5Http {
    public static void main(String[] args) throws Exception {
        BufferedReader reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.US_ASCII));
        System.out.println("READY " + TimeZone.getDefault().getID());
        System.out.flush();
        String line;
        while ((line = reader.readLine()) != null) {
            String[] parts = line.split(" ", -1);
            String path = parts[1];
            if (!path.startsWith("/api/v0.1/rooms")) {
                throw new IOException("Unexpected API path");
            }
            URL url = new URL("http", "10.0.2.2", Integer.parseInt(args[0]), path);
            HttpURLConnection conn = (HttpURLConnection) url.openConnection(Proxy.NO_PROXY);
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(12000);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestMethod(parts[0]);
            conn.setRequestProperty("Accept-Encoding", "identity");
            if (!parts[2].equals("-")) {
                conn.setRequestProperty("Authorization", "Bearer " + parts[2]);
            }
            if (!parts[3].equals("-")) {
                conn.setRequestProperty("Idempotency-Key", parts[3]);
            }
            if (!parts[4].equals("-")) {
                byte[] body = Base64.getDecoder().decode(parts[4]);
                conn.setRequestProperty("Content-Type", "application/json");
                conn.setDoOutput(true);
                conn.setFixedLengthStreamingMode(body.length);
                try (OutputStream out = conn.getOutputStream()) {
                    out.write(body);
                }
            }
            int status = conn.getResponseCode();
            ByteArrayOutputStream result = new ByteArrayOutputStream();
            try (InputStream in = status >= 400 ? conn.getErrorStream() : conn.getInputStream()) {
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) != -1) {
                    result.write(buf, 0, n);
                }
            }
            if (conn.getContentLength() != result.size()) {
                throw new IOException("Unexpected response size");
            }
            String data = Base64.getEncoder().encodeToString(result.toByteArray());
            System.out.println(status + " " + result.size() + " " + data);
            System.out.flush();
        }
    }
}
