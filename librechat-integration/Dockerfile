# Mantem todos os componentes e dependencias do LibreChat ja utilizado no kit.
FROM registry.librechat.ai/librechat-ai/librechat:v0.8.9@sha256:4a3967a47031c1fdba8302a6a341be7671101e40b617f7934ba25aac69fcea2b
WORKDIR /app

# A compilacao React foi feita previamente: o PC do cliente nao precisa de npm ci.
# Eliminar o dist antigo evita ficheiros obsoletos e mapas de codigo na imagem final.
USER root
RUN rm -rf /app/client/dist
COPY --chown=node:node dist/ /app/client/dist/
COPY --chown=node:node users-admin-router.cjs /app/api/server/users-admin-router.cjs
COPY --chown=node:node company-data-proxy.cjs /app/api/server/company-data-proxy.cjs
COPY --chown=node:node install-bridge.cjs /tmp/install-bridge.cjs
# A ponte e montada antes dos parsers, preservando o corpo multipart como stream.
RUN node /tmp/install-bridge.cjs /app/api/server/index.js \
    && rm /tmp/install-bridge.cjs
USER node
# O CMD e o resto da configuracao sao herdados da imagem oficial.
