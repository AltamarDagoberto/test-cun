# SKILLS.md

Cómo usé IA mientras hacía esta prueba. Lo escribo porque el PDF lo pide explícitamente, pero también porque me sirve a mí dejar claro qué decisiones son mías y qué partes acelero con herramientas.

## Qué herramienta usé

Claude Code (Anthropic), corriendo en mi terminal local, conectado a la carpeta del módulo. Es básicamente un asistente de programación al que le hablo en español, tiene acceso a leer y escribir archivos, y le puedo pedir que ejecute comandos. Para esta prueba lo usé como acelerador de tipeo y como segundo par de ojos.

## Qué le pedí que generara y qué hice yo

La arquitectura la pensé antes de tocar código. Esto significa: qué modelos iban a existir, por qué un modelo de staging separado en vez de meterlo todo en `sale.order` con campos custom, qué iba en el controlador y qué en el modelo, cómo iba a manejar la idempotencia (UNIQUE en BD, no solo check en Python), cómo iba a autenticar la API (key en header, no JWT porque acá es server-to-server entre sistemas conocidos). Todo eso se lo expliqué a la IA antes de pedirle que escribiera nada — no al revés.

A partir de ahí, le delegué el scaffolding del módulo: la estructura de carpetas, los `__init__.py`, el `__manifest__.py` con sus dependencias. Esto es trabajo mecánico que cada vez que arranco un módulo Odoo nuevo hago casi igual; tener un asistente que lo escupe en 10 segundos en vez de 10 minutos es ganancia limpia.

Las vistas XML también las generé con su ayuda. En Odoo las vistas son MUY repetitivas — tree, form, search, todas siguen patrones que ya conozco. Le pasé el modelo con sus campos y le pedí las vistas estándar, después revisé y ajusté los detalles: las `decoration-*` por estado, el `attrs` para esconder el botón "Reprocesar" cuando la orden ya está en `done`, los IDs de los `<record>` para que sigan la convención que uso.

Los tests fue otro caso de uso bueno. Le pasé `_validate_payload` ya escrito y le dije "generame un test por cada rama de validación". Después revisé que las aserciones tuvieran sentido y ajusté algunos nombres. Sin IA esto me llevaba el doble: con IA me concentro en pensar **qué** quiero validar, no en el boilerplate de armar cada `TransactionCase`.

La documentación (`README.md`, `docs/api.md`, este archivo) la escribí en pasadas. Primer borrador lo generaba a partir del código ya hecho, después le pasaba por encima y reescribía los párrafos para que sonaran como yo escribo — no como manual técnico genérico. Si lees AGENTS.md y este archivo, vas a notar que el tono es más conversacional que lo que sale por defecto: eso es edición humana sobre primer borrador asistido.

La adaptación SQL Oracle ↔ PostgreSQL la armamos entre los dos. La IA me dio la tabla de equivalencias de funciones (NOW vs SYSDATE, etc.) — eso es algo que se busca en Google igual, da lo mismo de dónde venga. Pero la parte de "para producción yo recomendaría ETL programado en vez de oracle_fdw porque..." la escribí yo, porque es opinión y experiencia, no dato.

## Qué NO le delegué a propósito

El diagrama lógico lo hice yo en draw.io y lo expresé en Mermaid para que renderice en GitHub. La razón es práctica: voy a tener que explicar ese diagrama en la entrevista. Si la IA me lo dibuja y yo solo lo pego, en la entrevista voy a quedar mal si me preguntan por qué `external_order` apunta a `sale_order` con `ondelete='set null'` y no con `restrict`.

Las decisiones de diseño tampoco las delegué. Cosas como "el cliente se busca por VAT", "el producto se busca por `default_code`", "si el producto no existe es error de validación, no se crea automáticamente". Esas las pensé yo basado en cómo trabaja una empresa B2B real y se las pasé a la IA como dadas.

Y un detalle de estilo: los comentarios en el código los reescribí muchos a mano. La IA tiende a comentar el "qué" (que es obvio mirando el código) y a hacerlo en inglés. Yo prefiero comentar el "por qué" y en español. Si pasás por `models/external_order.py` y `controllers/api.py` vas a ver comentarios tipo *"No me fío solo de validaciones en Python"* o *"Lo defino arriba como constante para que sea fácil cambiarlo en un solo sitio"* — eso es voz mía editando sobre los comentarios que salieron por defecto.

## Cómo se nota cuándo es IA pura vs editado

Honestamente: si dejara los archivos como vienen del primer prompt, se notaría. La IA tiende a:

- Usar listas con bullets para todo, incluso cuando una frase corrida quedaría mejor.
- Comentar en inglés a menos que se le diga explícitamente.
- Explicar lo obvio ("This method validates the payload").
- Estructurar con muchos encabezados y secciones tipo "Reflexión" / "Conclusión".
- Usar emojis cuando uno no los pidió.

Edité para sacar eso. Mi código se lee mejor con párrafos cortos y comentarios que digan por qué, no qué. Si el evaluador compara el código de `external_order.py` con un módulo Odoo recién generado por IA, debería notar la diferencia.

## Por qué uso IA en vez de no usarla

Porque la prueba dice 4 días y yo quería entregar algo más completo que el mínimo. Sin IA habría llegado a:
- Modelos y controlador funcionando.
- Tests básicos.
- Un README cortico.

Con IA llegué a:
- Todo lo anterior, **más** los puntos extra de Postman + SQL + diagrama + AGENTS + esto.
- Más tests (21 entre los dos archivos).
- Documentación más completa.

La IA no me hizo mejor programador. Me hizo más rápido en lo aburrido para tener más tiempo en lo interesante.
