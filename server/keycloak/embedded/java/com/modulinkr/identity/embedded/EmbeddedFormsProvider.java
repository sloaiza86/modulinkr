package com.modulinkr.identity.embedded;

import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.stream.Collectors;
import jakarta.ws.rs.core.Response;
import org.keycloak.forms.login.freemarker.FreeMarkerLoginFormsProvider;
import org.keycloak.forms.login.MessageType;
import org.keycloak.forms.login.freemarker.model.AuthenticationContextBean;
import org.keycloak.forms.login.freemarker.model.RecoveryAuthnCodesBean;
import org.keycloak.forms.login.freemarker.model.TotpBean;
import org.keycloak.forms.login.freemarker.model.UrlBean;
import org.keycloak.models.Constants;
import org.keycloak.models.KeycloakSession;
import org.keycloak.theme.Theme;

/** Representación JSON para los formularios de ModuLinkr, con autenticadores nativos. */
public final class EmbeddedFormsProvider extends FreeMarkerLoginFormsProvider {
    private static final Map<String, String> STEPS = Map.ofEntries(
        Map.entry("login.ftl", "credentials"),
        Map.entry("login-update-password.ftl", "update_password"),
        Map.entry("login-config-totp.ftl", "configure_totp"),
        Map.entry("login-recovery-authn-code-config.ftl", "configure_recovery_codes"),
        Map.entry("login-otp.ftl", "otp"),
        Map.entry("login-recovery-authn-code-input.ftl", "recovery_code"),
        Map.entry("select-authenticator.ftl", "select_factor"),
        Map.entry("error.ftl", "error"),
        Map.entry("login-page-expired.ftl", "expired")
    );

    public EmbeddedFormsProvider(KeycloakSession session) {
        super(session);
    }

    @Override
    protected Response processTemplate(Theme theme, String template, Locale locale) {
        // La representación requiere activación explícita por cliente y petición.
        boolean enabled = realm != null
            && client != null && "true".equals(client.getAttribute("modulinkr.embedded_login"))
            && "1".equals(session.getContext().getHttpRequest().getHttpHeaders().getHeaderString("X-Modulinkr-Embedded-Login"));
        if (!enabled) return super.processTemplate(theme, template, locale);

        String step = STEPS.get(template);
        if ("info.ftl".equals(template)) {
            if (attributes.get("actionUri") != null) step = "confirm_action";
            else if (messages != null && messages.stream().anyMatch(message -> "accountUpdatedMessage".equals(message.getMessage()))) step = "recovery_complete";
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("schema_version", 1);
        result.put("step", step == null ? "unsupported" : step);
        if (step == null) {
            result.put("unsupported_template", template);
            return response(501, result);
        }

        UrlBean urls = (UrlBean) attributes.get("url");
        if (urls != null && urls.hasAction()) result.put("action", urls.getLoginAction());
        if ("confirm_action".equals(step)) {
            result.put("action", attributes.get("actionUri").toString());
            String purpose = actionPurpose(attributes.get(Constants.TEMPLATE_ATTR_REQUIRED_ACTIONS));
            if (purpose != null) {
                result.put("purpose", purpose);
            }
        }
        result.put("errors", messages == null || messageType != MessageType.ERROR ? List.of() : messages.stream()
            .map(message -> Map.of("field", message.getField() == null ? "" : message.getField(),
                                  "code", message.getMessage()))
            .collect(Collectors.toList()));

        if ("configure_totp".equals(step)) {
            TotpBean totp = (TotpBean) attributes.get("totp");
            result.put("totp_secret", totp.getTotpSecret());
            result.put("totp_secret_encoded", totp.getTotpSecretEncoded());
            result.put("totp_qr", totp.getTotpSecretQrCode());
        }
        if ("configure_recovery_codes".equals(step)) {
            RecoveryAuthnCodesBean recovery = (RecoveryAuthnCodesBean) attributes.get("recoveryAuthnCodesConfigBean");
            result.put("recovery_codes", recovery.getGeneratedRecoveryAuthnCodesList());
            result.put("generated_at", recovery.getGeneratedAt());
        }
        AuthenticationContextBean auth = (AuthenticationContextBean) attributes.get("auth");
        if (auth != null) {
            result.put("can_select_factor", auth.showTryAnotherWayLink());
            result.put("factors", auth.getAuthenticationSelections().stream()
                .map(option -> Map.of("id", option.getAuthExecId(), "label", option.getDisplayName()))
                .collect(Collectors.toList()));
        }
        return response(status == null ? 200 : status.getStatusCode(), result);
    }

    private static String actionPurpose(Object requiredActions) {
        if (!(requiredActions instanceof Collection<?> actions)) {
            return null;
        }
        boolean verifyEmail = actions.contains("VERIFY_EMAIL");
        boolean updatePassword = actions.contains("UPDATE_PASSWORD");
        if (actions.size() == 2 && verifyEmail && updatePassword) {
            return "invitation";
        }
        if (actions.size() == 1 && verifyEmail) {
            return "verify_email";
        }
        if (actions.size() == 1 && updatePassword) {
            return "password_reset";
        }
        return null;
    }

    private Response response(int code, Map<String, Object> data) {
        return Response.status(code).type("application/json").entity(data)
            .header("Cache-Control", "no-store").header("Pragma", "no-cache")
            .header("X-Content-Type-Options", "nosniff").build();
    }
}
