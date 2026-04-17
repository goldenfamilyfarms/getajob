# GetAJob Frontend
# React + shadcn/ui dashboard served by nginx
FROM node:20-alpine AS builder

WORKDIR /app

# Copy package files for layer caching
COPY frontend/package.json frontend/package-lock.json* ./

# Install dependencies
RUN npm ci --prefer-offline 2>/dev/null || npm install

# Copy source code
COPY frontend/ ./

# Build for production
RUN npm run build

# Production stage — serve with nginx
FROM nginx:alpine

# Copy custom nginx config
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf

# Copy built assets
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD wget -q --spider http://localhost:3000/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
