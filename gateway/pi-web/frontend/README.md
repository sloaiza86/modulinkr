# Interfaz web del Gateway

La interfaz se compila con React, TypeScript, Vite y Tailwind CSS. El [servicio web](../web_service.py) entrega los archivos locales al navegador. El acceso a los datos depende de la sesión y de los permisos de la cuenta.

## Puntos de entrada

[`src/main.tsx`](src/main.tsx) carga el idioma antes de abrir la aplicación. La raíz utiliza el [espacio de trabajo](src/interface/runtime.js). Las páginas de acceso, configuración inicial y recuperación se abren desde el [portal](src/interface/access/portal-entry.jsx).

| Ruta | Contenido |
|---|---|
| [Interfaz](src/interface/) | Vistas, navegación y estados de la aplicación |
| [Componentes](src/components/) | Controles reutilizables y elementos de presentación |
| [Biblioteca](src/lib/) | Acceso a las API, preferencias, transformaciones y USB |
| [Textos](src/locales/) | Mensajes de los siete idiomas |
| [Ayuda](src/help/) | Lector de los [manuales instalados](../../../docs/help/README.md) |
| [Pruebas](tests/) | Contratos, modelos y comprobaciones de los componentes |

Parte del código de [`src/review/`](src/review/) se utiliza en la aplicación. La configuración de shadcn/ui se conserva en [`components.json`](components.json). El [inventario de dependencias](../../../licensing/npm.tsv) identifica las versiones resueltas y sus avisos de licencia.

## Preparación

Se necesita Node.js 24 y la versión de npm indicada en [`package.json`](package.json). Desde la raíz del repositorio se descargan las dos bibliotecas del navegador y se instalan las versiones de [`package-lock.json`](package-lock.json).

```bash
bash gateway/pi-web/get_vendor.sh
cd gateway/pi-web/frontend
npm ci
```

Durante la instalación se aplican los ajustes locales de [seguridad](scripts/apply-security-patches.mjs) y [accesibilidad](scripts/apply-accessibility-patches.mjs). El inicio del entorno de desarrollo, las pruebas y la compilación comprueban que se mantienen. Si se omiten los scripts de instalación se necesita ejecutar `npm run postinstall` antes de continuar.

## Comprobación local

En la misma carpeta se pueden ejecutar las pruebas y generar la compilación. Se conserva el resto del árbol porque la aplicación incluye la ayuda sin conexión y los avisos de terceros.

```bash
npm test
npm run build
```

La compilación comprueba los tipos y genera `dist/`. Para trabajar con Vite en el equipo de desarrollo se utiliza `npm run dev -- --host 127.0.0.1`. Este comando solo inicia el servidor de desarrollo de la interfaz. Las operaciones que requieren el Gateway, el Servidor o el hardware se comprueban en el entorno correspondiente.

El [constructor de paquetes](../../../tools/build_update_candidates.sh) prepara la compilación de distribución. El [servicio de archivos](../gui_v2.py) utiliza los recursos de la edición instalada.
