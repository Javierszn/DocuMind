# DocuMind

[![CI](https://github.com/Javierszn/DocuMind/actions/workflows/ci.yml/badge.svg)](https://github.com/Javierszn/DocuMind/actions/workflows/ci.yml)

DocuMind es un asistente de conocimiento interno en español de México. Consulta una colección a la vez y permite comprobar cada respuesta en el fragmento original, con la página del PDF o el encabezado de la sección. Si no encuentra evidencia suficiente, lo indica y registra la pregunta en Analítica.

## Inicio rápido

### Docker Compose

```sh
docker compose up --build --wait
```

Compose conecta Next.js a FastAPI por la red interna y usa Qdrant por HTTP. Los volúmenes conservan SQLite, archivos originales e índice al detener los servicios. [Abrir DocuMind](http://localhost:3000) · [API interactiva](http://127.0.0.1:8000/docs)

### Desarrollo local

Requiere **Python 3.12** y **Node.js 22 o superior**. El backend inicia Qdrant embebido y prepara los documentos demo automáticamente. En PowerShell, abre una terminal por servicio desde la raíz del proyecto.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m uvicorn documind.main:app --reload
```

```powershell
cd frontend
npm ci
npm run dev
```

En macOS y Linux, crea el entorno con `python3.12 -m venv .venv` y ejecuta `.venv/bin/python` en los pasos de Python. Para guardar ajustes, copia [`.env.example`](.env.example) a `.env` en la raíz. Next.js lee sus propios cambios locales de `frontend/.env.local`.

### Gemini Free Tier

1. Crea una clave en Google AI Studio. [Claves de Gemini](https://aistudio.google.com/api-keys)
2. Guarda la clave en `GEMINI_API_KEY` en el `.env` de la raíz y reinicia el backend. Con Compose, vuelve a ejecutar `docker compose up -d` para aplicar los cambios.
3. Los modelos predeterminados son `gemini-embedding-001` y `gemini-2.5-flash`. Puedes elegir otros mediante `GEMINI_EMBEDDING_MODEL` y `GEMINI_GENERATION_MODEL`. El modelo de embeddings debe admitir 768 dimensiones.

Gemini recibe preguntas, texto y, al aplicar OCR, las páginas escaneadas como PDF de una página. Usa el nivel gratuito con documentos demo o con contenido aprobado para ese tratamiento. Revisa las cuotas, disponibilidad de modelos y condiciones de uso de datos antes de activar el proveedor. [Precios y tratamiento de datos](https://aistudio.google.com/docs/pricing) · [Procesamiento de documentos](https://aistudio.google.com/docs/document-processing)

Con `GEMINI_API_KEY` vacía, las búsquedas y respuestas se procesan en tu equipo. Si Gemini falla tras activarlo, la API responde con HTTP 503 y la consulta puede reintentarse. Una falla del proveedor queda fuera del registro de brechas.

## Cuentas y permisos

Con `SEED_DEMO=true`, la pantalla de inicio de sesión incluye accesos rápidos para estas cuentas de desarrollo.

| Acceso rápido | Correo | Contraseña demo | Espacios |
| --- | --- | --- | --- |
| Admin | `admin@documind.demo` | `DemoAdmin!2026` | Todos |
| Editor RH | `rh@documind.demo` | `DemoEditor!2026` | Operaciones y RH |
| Lector TI | `lector@documind.demo` | `DemoLector!2026` | Seguridad y TI |

| Permiso | Admin | Editor | Reader |
| --- | --- | --- | --- |
| Listar espacios, hacer consultas y descargar originales | Todos los espacios | Espacios asignados | Espacios asignados |
| Subir y eliminar documentos | Todos los espacios | Espacios asignados | — |
| Registrar feedback | Todas las consultas | Sus propias consultas en espacios asignados | Sus propias consultas en espacios asignados |
| Crear espacios, gestionar cuentas y asignaciones | Sí | — | — |
| Consultar analítica global | Sí | — | — |

La API valida un JWT HS256 con vencimiento y comprueba el rol y las asignaciones actuales en SQLite en cada petición. La autorización del espacio se comprueba antes de recuperar evidencia en Qdrant. El token se guarda en la sesión de la pestaña y se borra al cerrar sesión o ante un HTTP 401.

Para un despliegue con cuentas reales, configura `DOCUMIND_ENV=production`, `SEED_DEMO=false` y un `JWT_SECRET_KEY` aleatorio de al menos 32 bytes. Puedes generarlo con `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Para crear el primer Admin, define `DOCUMIND_ADMIN_EMAIL` y `DOCUMIND_ADMIN_PASSWORD` en el arranque. Si ya existe la cuenta, el arranque conserva su contraseña. En desarrollo con la clave vacía, el backend genera una por proceso y las sesiones caducan al reiniciarlo.

| Inicio de sesión | Gestión de accesos |
| --- | --- |
| ![Inicio de sesión y accesos rápidos demo](docs/screenshots/login.jpg) | ![Cuentas con roles y espacios asignados](docs/screenshots/accesos.jpg) |

## PDF escaneados

Al subir un PDF, DocuMind lee el texto digital de cada página. Una página con menos de 20 caracteres alfanuméricos pasa a OCR si Gemini está configurado. La transcripción se vincula al número físico de la página original y la Biblioteca indica cuántas páginas se procesaron con OCR.

En modo local, un PDF totalmente escaneado devuelve HTTP 422 con `application/problem+json` y el mensaje para activar `GEMINI_API_KEY`. Si el PDF es mixto, se indexan las páginas con texto suficiente y el aviso de OCR enumera las páginas omitidas. El OCR se ejecuta durante la ingesta. Los documentos ya indexados conservan su estado.

## Recorrido

En **Operaciones y RH**, prueba «¿Cuál es el tope de viáticos?» y abre **[1]** para ver la sección y descargar la política. «¿Cuántos días de vacaciones corresponden?» muestra los tramos de antigüedad del manual. «¿Cuál es el horario del comedor?» devuelve **Sin respaldo documental** y aparece en Analítica. En **Seguridad y TI**, puedes consultar el requisito de autenticación multifactor.

«Hola» o «¿Qué documentos hay en este espacio?» muestra el catálogo de documentos indexados del espacio activo. Estos intercambios quedan fuera de las métricas de consultas y brechas. El hilo conserva hasta 12 preguntas y respuestas por espacio mientras la app está abierta. Cada cita conserva su vínculo con la respuesta original y **Limpiar hilo** vacía la conversación visible del espacio.

### Asistente y evidencia

![Respuesta con una cita y su fragmento resaltado](docs/screenshots/asistente.jpg)

### Biblioteca y analítica

| Biblioteca de documentos | Analítica y brechas |
| --- | --- |
| ![Biblioteca con los archivos del espacio y su estado](docs/screenshots/biblioteca.jpg) | ![Métricas, fuentes citadas y preguntas sin respuesta](docs/screenshots/analitica.jpg) |

## Arquitectura RAG

```mermaid
flowchart LR
    UI["Next.js · Asistente, biblioteca y accesos"] --> API["FastAPI · JWT y permisos por espacio"]
    API --> Ingest["Ingesta · Validación, SHA-256 y fragmentación"]
    Ingest --> OCR["Gemini · OCR por página"]
    Ingest --> Files["AppData/files · Originales"]
    Ingest --> DB["SQLite · Cuentas, espacios, documentos y consultas"]
    DB --> API
    Ingest --> Q["Qdrant · Texto, ubicación y vectores"]
    API --> Ask["Consulta · Filtro por espacio activo"]
    Q --> Ask
    DB --> Ask
    Ask --> Local["Modo local · BM25 + coseno TF-IDF"]
    Ask --> Hybrid["Modo Gemini · Embeddings + señal léxica"]
    Hybrid --> Q
    Local --> Evidence["Umbral, extractos literales y citas"]
    Hybrid --> Select["Gemini Flash · Borrador y selección de evidencia"]
    Select --> Evidence
    Evidence --> DB
    Evidence --> UI
```

## Decisiones técnicas

| Decisión | Aplicación |
| --- | --- |
| **Ubicaciones comprobables** | `pypdf` conserva el número de página físico para texto digital y OCR. DOCX, Markdown y TXT citan por encabezado cuando existe. La paginación de Word depende del renderizado. |
| **Ingesta recuperable** | Límite de 15 MiB, validación de formato y deduplicación SHA-256 dentro de cada espacio. Los fragmentos tienen un objetivo de 820 caracteres y unos 150 de solape, sin cruzar páginas ni secciones. Al arrancar, se limpian las operaciones que quedaron a medias. |
| **Respuestas trazables** | El modo local exige coincidencias en un pasaje y aplica el umbral de relevancia. Gemini redacta un borrador en español de México. La API coteja cada cita con el fragmento original y pide una segunda verificación con esas citas. Si el borrador queda sin validar, muestra los extractos literales. Si las fuentes son insuficientes, el asistente se abstiene. El score representa relevancia de búsqueda. |
| **Índice persistente** | Qdrant guarda los fragmentos y su ubicación. Los embeddings faltantes se generan y guardan al hacer la primera consulta con el modelo elegido en cada espacio. El modo embebido admite un proceso de backend a la vez. |
| **Historial y métricas** | SQLite conserva el feedback y las citas históricas. Un documento eliminado desaparece del archivo, el catálogo y el índice. El ranking cuenta consultas que citaron cada documento vigente y la tabla muestra hasta 50 brechas recientes. |
| **Interfaz editorial** | Marfil, verde tinta y tipografía Plus Jakarta Sans, con JetBrains Mono para citas y relevancia. El panel de evidencia se mantiene al lado en escritorio y se mueve debajo en móvil. La entrada de evidencia usa una transición breve y respeta el movimiento reducido. |

Al actualizar una instalación, el backend añade las tablas de cuentas y membresías y los campos de OCR y autoría. Se conservan los documentos, las consultas y los vectores existentes. Las consultas históricas sin autor quedan bajo control del Admin.

### Configuración

| Variable | Uso |
| --- | --- |
| `DOCUMIND_DATA_DIR` | Directorio de persistencia. Predeterminado `backend/AppData/` al iniciar desde el backend. |
| `QDRANT_URL` | Vacía activa el almacenamiento embebido en `AppData/qdrant/`. Compose usa `http://qdrant:6333`. |
| `QDRANT_API_KEY` | Clave opcional para una instancia Qdrant HTTP autenticada. |
| `SEED_DEMO` | `true` crea los documentos y cuentas de demostración. `false` oculta los accesos rápidos y desactiva el acceso de las cuentas demo existentes. |
| `DOCUMIND_ENV` | `development` por defecto. `production` requiere una clave explícita y las cuentas demo desactivadas. |
| `JWT_SECRET_KEY` · `JWT_TTL_MINUTES` | Clave de firma HS256 y duración de la sesión en minutos. El valor predeterminado de duración es 60. |
| `DOCUMIND_ADMIN_EMAIL` · `DOCUMIND_ADMIN_PASSWORD` | Credenciales para crear el Admin inicial fuera de la demo. |
| `MIN_RELEVANCE_SCORE` | Umbral de 0 a 1. Predeterminado `0.32`. |
| `BACKEND_URL` | Destino de los rewrites de Next.js. El valor local es `http://127.0.0.1:8000` y Compose usa `http://backend:8000`. |
| `NEXT_PUBLIC_API_URL` | URL pública del backend cuando se desea acceso directo desde el navegador. Vacía usa el proxy del mismo origen. La variable se aplica al compilar el frontend de producción. |
| `CORS_ORIGINS` | Lista JSON de orígenes autorizados para acceso directo. |

## API

Envía `Authorization: Bearer <access_token>` para las rutas protegidas. La API devuelve HTTP 401 cuando falta una sesión válida y HTTP 403 cuando el rol o las asignaciones impiden la operación.

| Método y ruta | Función |
| --- | --- |
| `GET /health` | Estado y modo de consulta. |
| `POST /api/auth/login` · `GET /api/auth/me` | Iniciar sesión con `email` y `password` u obtener el perfil con `workspace_ids`. |
| `GET /api/users` · `POST /api/users` | Listar o crear cuentas como Admin. El alta recibe `email`, `full_name`, `password`, `role` y `workspace_ids` opcional. |
| `PATCH /api/users/{id}/workspaces` | Reemplazar asignaciones con `workspace_ids`. Una lista vacía revoca los espacios de esa cuenta. |
| `GET /api/workspaces` · `POST /api/workspaces` | Listar o crear espacios. El alta recibe `name`. |
| `GET /api/documents?workspaceId=…` · `POST /api/documents` | Listar documentos o subir un multipart con `workspaceId` y `file`. |
| `GET /api/documents/{id}/file` · `DELETE /api/documents/{id}` | Descargar el original o eliminar el documento. |
| `POST /api/ask` | Recibe `workspaceId` y `question`. Devuelve respuesta, estado, modo, score y citas. Los mensajes de catálogo usan `kind: "catalog"` con `queryId: null`. |
| `POST /api/queries/{id}/feedback` | Guarda `helpful` como booleano. |
| `GET /api/analytics` | Métricas, documentos más citados y brechas. `grounded_rate` es una proporción de 0 a 1. |

## Verificación

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy
```

```sh
cd frontend
npm ci
npm run lint
npm run build
```

CI ejecuta las mismas comprobaciones en cada push y pull request. Las pruebas cubren autenticación, aislamiento de espacios, revocación de acceso, OCR de páginas individuales y migración de SQLite. Las llamadas a Gemini se simulan para verificar el OCR, la reutilización de embeddings y el rechazo de citas inventadas.
