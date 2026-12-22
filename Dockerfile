FROM python:3.12-slim
WORKDIR /app
COPY server.py ./server.py
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "-c", "import os,server; s=server.make_server('0.0.0.0',int(os.environ.get('PORT','8080'))); print('IPMA Relay listening on port',s.server_address[1],flush=True); s.serve_forever()"]
