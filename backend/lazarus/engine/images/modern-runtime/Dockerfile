# Lazarus DB modern verification runtime: CPython 3.11 + the libraries a
# generated FastAPI/SQLAlchemy/PostgreSQL application may import. Built once
# with network access; verification containers run it with no internet.
FROM python@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34
RUN pip install --no-cache-dir \
      "sqlalchemy==2.0.35" "psycopg[binary]==3.2.3" "fastapi==0.115.0" "pydantic==2.9.2" \
      "argon2-cffi==23.1.0" "httpx==0.27.2" "alembic==1.13.3" "pytest==8.3.3" \
 && python -c "import sqlalchemy, psycopg, fastapi, argon2; print('ok')"
USER 1001:1001
