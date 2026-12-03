FROM node:20-alpine
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci || npm install
COPY . .
ARG VITE_API_URL=http://localhost:8000/api
ENV VITE_API_URL=$VITE_API_URL
# AI Policy Assistant / Knowledge base UI: off unless the document and rag services are deployed too.
ARG VITE_ENABLE_AI_FEATURES=false
ENV VITE_ENABLE_AI_FEATURES=$VITE_ENABLE_AI_FEATURES
RUN npm run build
EXPOSE 5173
CMD ["npm", "run", "preview", "--", "--host", "0.0.0.0", "--port", "5173"]
