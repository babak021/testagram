FROM node:22-alpine
WORKDIR /app
COPY package.json .
RUN npm install --omit=dev --no-audit --no-fund && mkdir -p /data && chown node:node /data
COPY index.js .
USER node
CMD ["node", "index.js"]
