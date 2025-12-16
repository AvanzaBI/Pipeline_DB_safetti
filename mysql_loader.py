# mysql_loader.py
import os
import math
import tempfile
from typing import List, Optional, Tuple
import numpy as np
import datetime as dt
import pandas as pd
import pymysql
from pymysql.constants import CLIENT
import re

# Usa el certificado que descargaste antes
SSL_CA = os.path.expanduser("~/DigiCertGlobalRootG2.crt.pem")

def _get_table_columns(conn, table):
    with conn.cursor() as c:
        c.execute(f"SHOW COLUMNS FROM `{table}`")
        return [row[0] for row in c.fetchall()]

def _align_df_to_table(conn, df, table):
    tbl_cols = _get_table_columns(conn, table)
    # Mantén solo intersección y en el orden de la tabla
    keep = [c for c in tbl_cols if c in df.columns]
    missing_in_df = [c for c in tbl_cols if c not in df.columns]
    extra_in_df   = [c for c in df.columns if c not in tbl_cols]
    if extra_in_df:
        print(f"[WARN] Columnas extra en DF ignoradas: {extra_in_df}")
    if missing_in_df:
        print(f"[WARN] Columnas faltantes respecto a la tabla: {missing_in_df}")
    return df[keep], keep


def _coerce_for_mysql(value):
    """Convierte valores de pandas/numpy a tipos nativos seguros para PyMySQL."""
    # NaN / NA -> None
    if value is None:
        return None
    # pandas NA scalars
    try:
        import pandas as pd  # por si acaso
        if pd.isna(value):
            return None
    except Exception:
        pass
    # numpy scalars -> python
    if isinstance(value, (np.generic,)):
        value = value.item()
    # Timestamps / datetimes
    try:
        import pandas as pd
        if isinstance(value, pd.Timestamp):
            # to_pydatetime conserva tz-naive/aware
            return value.to_pydatetime()
    except Exception:
        pass
    if isinstance(value, (dt.date, dt.datetime)):
        return value  # PyMySQL los maneja
    return value

def get_mysql_conn():
    """
    Devuelve una conexión MySQL con:
    - SSL (requerido por Azure MySQL cuando require_secure_transport=ON)
    - LOCAL INFILE habilitado (para LOAD DATA LOCAL INFILE)
    """
    conn = pymysql.connect(
        host=os.getenv("MYSQL_HOST"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER"),
        password=os.getenv("MYSQL_PASSWORD"),
        database=os.getenv("MYSQL_DATABASE"),
        charset="utf8mb4",
        client_flag=CLIENT.LOCAL_FILES,
        local_infile=1,
        ssl={"ca": SSL_CA},
    )
    # Debug opcional: ver sql_mode de la sesión
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT @@sql_mode;")
            print("[DEBUG sql_mode loader]", cur.fetchone())
    except Exception:
        pass

    return conn


def _split_schema_table(full_name: str) -> Tuple[Optional[str], str]:
    """
    Separa 'schema.table' o devuelve (None, 'table') si no hay schema.
    """
    if "." in full_name:
        schema, table = full_name.split(".", 1)
        return schema, table
    return None, full_name


def _quote_ident(ident: str) -> str:
    """Envuelve un identificador con backticks, escapando backticks internos."""
    return "`" + ident.replace("`", "``") + "`"


def _full_table_name(table: str) -> str:
    schema, tbl = _split_schema_table(table)
    if schema:
        return f"{_quote_ident(schema)}.{_quote_ident(tbl)}"
    return _quote_ident(tbl)


def _df_to_temp_csv(df: pd.DataFrame, line_ending: str = "\n") -> str:
    r"""
    Escribe un CSV temporal:
    - sin índice
    - NaN/NaT -> \\N (MySQL lo interpreta como NULL)
    - separador coma, con comillas dobles para campos con separadores
    - newline configurable
    Devuelve la ruta del archivo temporal.
    """
    tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8")
    df.to_csv(
        tmp,
        index=False,
        encoding="utf-8",
        lineterminator=line_ending,
        na_rep="\\N",  # <-- MUY IMPORTANTE: doble backslash para escribir \N literal
    )
    path = tmp.name
    tmp.close()
    return path


def _insert_executemany(
    conn,
    df: pd.DataFrame,
    table: str,
    column_list: List[str],
    chunk_size: int = 10000,
) -> int:
    """
    Inserta usando INSERT ... VALUES (%s, ...) con executemany por lotes.
    Convierte NaN a None y numpy/pandas scalars a tipos nativos.
    """
    total = 0
    cols_sql = ", ".join(_quote_ident(c) for c in column_list)
    placeholders = ", ".join(["%s"] * len(column_list))
    sql = f"INSERT INTO {_full_table_name(table)} ({cols_sql}) VALUES ({placeholders})"

    n = len(df)
    if n == 0:
        return 0

    with conn.cursor() as cur:
        cur.execute(
            "SET SESSION sql_mode = CONCAT_WS(',', @@sql_mode, "
            "'STRICT_TRANS_TABLES','NO_ZERO_DATE','NO_ZERO_IN_DATE')"
        )

        steps = math.ceil(n / chunk_size)
        for i in range(steps):
            start = i * chunk_size
            end = min(start + chunk_size, n)

            # ¡CLAVE!: pasar a object para que None no se convierta de vuelta a NaN
            sub = df.iloc[start:end][column_list].copy().astype(object)

            # Reemplazar cualquier NaN/NA por None
            sub = sub.where(pd.notna(sub), None)

            # Convertir fila por fila a tuplas con tipos seguros
            rows = []
            for tup in sub.itertuples(index=False, name=None):
                rows.append(tuple(_coerce_for_mysql(v) for v in tup))

            if rows:
                cur.executemany(sql, rows)
                total += (end - start)

    conn.commit()
    return total


def load_batch_to_mysql(
    df: pd.DataFrame,
    table: str,
    column_list: Optional[List[str]] = None,
    *,
    use_load_data_infile: bool = False,
    line_ending: str = "\n",
    sync_schema: bool = True,
    type_overrides: dict | None = None,
    align_to_table: bool = True
) -> int:
    r"""
    Carga masiva un DataFrame a MySQL.

    - Si use_load_data_infile=True: intenta usar LOAD DATA LOCAL INFILE (rápido).
      Si falla (políticas, permisos, etc.), hace fallback automático a executemany.

    - Si use_load_data_infile=False: usa directamente executemany en lotes.

    Retorna número de filas insertadas.
    """
    if df is None or df.empty:
        return 0

    # Columnas a insertar
    if column_list:
        missing = [c for c in column_list if c not in df.columns]
        if missing:
            raise ValueError(f"Faltan columnas requeridas en DataFrame: {missing}")
        df_to_insert = df[column_list].copy()
    else:
        column_list = list(df.columns)
        df_to_insert = df.copy()

    conn = get_mysql_conn()
    type_overrides = type_overrides or {}

    type_overrides = type_overrides or {}

    schema, tbl = _split_schema_table(table)
    if not schema:
        raise ValueError(f"Table sin schema: {table}")

    if sync_schema:
        add_missing_cols(conn, schema, tbl, df_to_insert.columns, type_overrides)

    if align_to_table:
        table_cols = fetch_table_cols(conn, schema, tbl)
        insert_cols = [c for c in table_cols if c in df_to_insert.columns]
        df_to_insert = df_to_insert[insert_cols]
        column_list = insert_cols
        
    # Camino turbo: LOAD DATA LOCAL INFILE
    if use_load_data_infile:
        tmp_path = _df_to_temp_csv(df_to_insert, line_ending=line_ending)
        try:
            cols_sql = "(" + ",".join(_quote_ident(c) for c in column_list) + ")"
            sql = f"""
                LOAD DATA LOCAL INFILE %s
                INTO TABLE {_full_table_name(table)}
                CHARACTER SET utf8mb4
                FIELDS TERMINATED BY ',' ENCLOSED BY '"'
                ESCAPED BY '\\\\'
                LINES TERMINATED BY %s
                IGNORE 1 LINES
                {cols_sql}
            """
            with conn.cursor() as cur:
                cur.execute(
                    "SET SESSION sql_mode = CONCAT_WS(',', @@sql_mode, "
                    "'STRICT_TRANS_TABLES','NO_ZERO_DATE','NO_ZERO_IN_DATE')"
                )
                cur.execute(sql, (tmp_path, line_ending))
            conn.commit()
            return len(df_to_insert)
        except Exception as e:
            print(f"    ⚠ LOAD DATA LOCAL INFILE falló, usando executemany. Motivo: {e}")
            # Fallback a executemany
            try:
                total = _insert_executemany(conn, df_to_insert, table, column_list, chunk_size=10000)
                return total
            finally:
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
        finally:
            # En caso de éxito también limpiamos
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    # Camino estándar: executemany por lotes
    total = _insert_executemany(conn, df_to_insert, table, column_list, chunk_size=10000)
    return total




def _clean_cols(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [re.sub(r"\s+", " ", str(c).strip()) for c in df.columns]
    return df

def apply_rename_map(df: pd.DataFrame, rename_map: dict) -> pd.DataFrame:
    df = _clean_cols(df)
    return df.rename(columns=rename_map or {})

def fetch_table_cols(conn, schema: str, table: str) -> list[str]:
    q = """
    SELECT COLUMN_NAME
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s
    ORDER BY ORDINAL_POSITION
    """
    with conn.cursor() as cur:
        cur.execute(q, (schema, table))
        return [r[0] for r in cur.fetchall()]

def add_missing_cols(conn, schema: str, table: str, df_cols, type_overrides=None):

    type_overrides = type_overrides or {}

    existing = set(fetch_table_cols(conn, schema, table))

    missing = []
    for c in df_cols:
        if c not in existing:
            missing.append(c)

    if not missing:
        return

    with conn.cursor() as cur:
        for c in missing:
            col_type = type_overrides.get(c, "VARCHAR(255) NULL")
            try:
                cur.execute(
                    f"ALTER TABLE `{schema}`.`{table}` ADD COLUMN `{c}` {col_type};"
                )
                existing.add(c)
            except pymysql.err.OperationalError as e:
                if e.args and e.args[0] == 1060:
                    print(f"[WARN] Columna ya existe, se omite: {c}")
                    continue
                raise
    conn.commit()

def align_df_to_table(df: pd.DataFrame, table_cols: list[str]) -> pd.DataFrame:
    df = df.copy()
    for c in table_cols:
        if c not in df.columns:
            df[c] = None
    return df[table_cols]
