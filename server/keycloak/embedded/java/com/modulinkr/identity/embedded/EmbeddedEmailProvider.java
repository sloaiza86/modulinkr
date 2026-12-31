package com.modulinkr.identity.embedded;

import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.URLDecoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.regex.Pattern;
import jakarta.ws.rs.core.HttpHeaders;
import org.keycloak.authentication.actiontoken.execactions.ExecuteActionsActionToken;
import org.keycloak.email.EmailException;
import org.keycloak.email.freemarker.FreeMarkerEmailTemplateProvider;
import org.keycloak.jose.jws.JWSInput;
import org.keycloak.models.ClientModel;
import org.keycloak.models.KeycloakSession;
import org.keycloak.protocol.oidc.utils.RedirectUtils;
import org.keycloak.util.JsonSerialization;

/** Conserva las plantillas nativas y dirige las acciones de ModuLinkr a su propia GUI. */
public final class EmbeddedEmailProvider extends FreeMarkerEmailTemplateProvider {
    private static final String MAIL_HEADER = "X-Modulinkr-Identity-Mail";
    private static final URI MAIL_ENDPOINT = URI.create("http://127.0.0.1:8081/internal/identity-mail");
    private static final Pattern NONCE = Pattern.compile("[0-9a-f]{64}");
    private static final int MAX_MESSAGE_BYTES = 262144;
    private static final HttpClient MAIL_CLIENT = HttpClient.newBuilder()
        .connectTimeout(Duration.ofSeconds(2))
        .followRedirects(HttpClient.Redirect.NEVER)
        .proxy(HttpClient.Builder.NO_PROXY)
        .version(HttpClient.Version.HTTP_1_1)
        .build();

    private String deliveryNonce;

    public EmbeddedEmailProvider(KeycloakSession session) { super(session); }

    @Override
    public void sendExecuteActions(String link, long expirationInMinutes) throws EmailException {
        String nonce = mailNonce();
        String destination = link;
        boolean embedded = false;
        try {
            String encoded = null;
            for (String pair : URI.create(link).getRawQuery().split("&")) {
                if (pair.startsWith("key=")) encoded = URLDecoder.decode(pair.substring(4), StandardCharsets.UTF_8);
            }
            if (encoded != null) {
                ExecuteActionsActionToken token = new JWSInput(encoded).readJsonContent(ExecuteActionsActionToken.class);
                ClientModel client = realm.getClientByClientId(token.getIssuedFor());
                if (client != null && "true".equals(client.getAttribute("modulinkr.embedded_login"))) {
                    String redirect = token.getRedirectUri();
                    URI uri = URI.create(redirect);
                    if (!"https".equals(uri.getScheme()) || uri.getUserInfo() != null || uri.getQuery() != null
                            || uri.getFragment() != null || !"/auth/recovery/complete".equals(uri.getPath())
                            || !redirect.equals(RedirectUtils.verifyRedirectUri(session, redirect, client))) {
                        throw new EmailException("identity_email_redirect_invalid");
                    }
                    destination = "https://" + uri.getRawAuthority() + "/login?recovery=1#action=" + encoded;
                    embedded = true;
                }
            }
        } catch (EmailException error) { throw error; }
        catch (Exception error) { throw new EmailException("identity_email_action_invalid"); }
        if (nonce != null && !embedded) {
            throw new EmailException("identity_email_route_invalid");
        }
        deliveryNonce = nonce;
        try {
            super.sendExecuteActions(destination, expirationInMinutes);
        } finally {
            deliveryNonce = null;
        }
    }

    private String mailNonce() throws EmailException {
        var nativeRequest = session.getContext().getHttpRequest();
        HttpHeaders headers = nativeRequest == null ? null : nativeRequest.getHttpHeaders();
        List<String> values = headers == null ? null : headers.getRequestHeader(MAIL_HEADER);
        if (values == null || values.isEmpty()) {
            return null;
        }
        if (values.size() != 1 || !NONCE.matcher(values.get(0)).matches()) {
            throw new EmailException("identity_email_grant_invalid");
        }
        return values.get(0);
    }

    @Override
    protected void send(String subject, String textBody, String htmlBody, String address) throws EmailException {
        if (deliveryNonce == null) {
            super.send(subject, textBody, htmlBody, address);
            return;
        }
        String recipient = address == null && user != null ? user.getEmail() : address;
        if (recipient == null || recipient.isBlank() || subject == null) {
            throw new EmailException("identity_email_message_invalid");
        }
        try {
            byte[] body = JsonSerialization.writeValueAsBytes(Map.of(
                "recipient", recipient, "subject", subject,
                "text", Objects.toString(textBody, ""), "html", Objects.toString(htmlBody, "")
            ));
            if (body.length > MAX_MESSAGE_BYTES) {
                throw new EmailException("identity_email_message_invalid");
            }
            HttpRequest request = HttpRequest.newBuilder(MAIL_ENDPOINT)
                .timeout(Duration.ofSeconds(14))
                .header("Content-Type", "application/json")
                .header(MAIL_HEADER, deliveryNonce)
                .POST(HttpRequest.BodyPublishers.ofByteArray(body))
                .build();
            HttpResponse<InputStream> response = MAIL_CLIENT.send(request, HttpResponse.BodyHandlers.ofInputStream());
            try (InputStream stream = response.body()) {
                if (response.statusCode() != 204) {
                    throw new EmailException("identity_email_delivery_failed");
                }
            }
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            throw new EmailException("identity_email_delivery_failed");
        } catch (IOException | RuntimeException error) {
            throw new EmailException("identity_email_delivery_failed");
        }
    }
}
