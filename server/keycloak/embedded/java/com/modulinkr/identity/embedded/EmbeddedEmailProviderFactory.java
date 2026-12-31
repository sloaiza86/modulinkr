package com.modulinkr.identity.embedded;
import org.keycloak.email.EmailTemplateProvider;
import org.keycloak.email.freemarker.FreeMarkerEmailTemplateProviderFactory;
import org.keycloak.models.KeycloakSession;

/** Registra la adaptación de enlaces, sin sustituir el envío SMTP nativo. */
public final class EmbeddedEmailProviderFactory extends FreeMarkerEmailTemplateProviderFactory {
    @Override public EmailTemplateProvider create(KeycloakSession session) { return new EmbeddedEmailProvider(session); }
    @Override public String getId() { return "modulinkr-embedded"; }
}
