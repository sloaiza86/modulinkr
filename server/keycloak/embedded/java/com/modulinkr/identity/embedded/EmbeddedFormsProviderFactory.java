package com.modulinkr.identity.embedded;

import org.keycloak.Config;
import org.keycloak.forms.login.LoginFormsProvider;
import org.keycloak.forms.login.LoginFormsProviderFactory;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.KeycloakSessionFactory;

/** Registra el proveedor de representación de ModuLinkr. */
public final class EmbeddedFormsProviderFactory implements LoginFormsProviderFactory {
    @Override public LoginFormsProvider create(KeycloakSession session) { return new EmbeddedFormsProvider(session); }
    @Override public String getId() { return "modulinkr-embedded"; }
    @Override public void init(Config.Scope config) { }
    @Override public void postInit(KeycloakSessionFactory factory) { }
    @Override public void close() { }
}
