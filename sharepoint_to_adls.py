# sharepoint_to_adls.py

import os
from io import BytesIO

import pandas as pd
from dotenv import load_dotenv

from office365.sharepoint.client_context import ClientContext
from office365.runtime.auth.user_credential import UserCredential

from storage import get_filesystem, get_root


def get_env(name: str, required: bool = True, default: str | None = None) -> str | None:
    """
    Leer variable de entorno y fallar con mensaje claro si falta.
    """
    value = os.getenv(name, default)
    if required and not value:
        raise ValueError(f"Falta la variable de entorno requerida: {name}")
    return value


def fetch_list_to_df(
    site_url: str,
    list_title: str,
    username: str,
    password: str,
    fields: list[str] | None = None,
) -> pd.DataFrame:
    """
    Lee una Microsoft List y la devuelve como DataFrame.
    """
    ctx = ClientContext(site_url).with_credentials(
        UserCredential(username, password)
    )
    sp_list = ctx.web.lists.get_by_title(list_title)
    items = sp_list.get_items()
    ctx.load(items)
    ctx.execute_query()

    rows = []
    for item in items:
        props = item.properties
        if fields:
            row = {f: props.get(f) for f in fields}
        else:
            row = dict(props)
        rows.append(row)

    df = pd.DataFrame(rows)
    return df


def upload_df_as_xlsx_to_adls(
    df: pd.DataFrame,
    base_prefix: str,
    subpath: str,
    filename: str,
):
    """
    Guarda un DataFrame como XLSX en ADLS Gen2,
    reemplaza el archivo si ya existe.
    """
    fs = get_filesystem()

    root = get_root(base_prefix, subpath)
    path = f"{root}/{filename}".strip("/")

    buf = BytesIO()
    df.to_excel(buf, index=False)
    buf.seek(0)

    file_client = fs.get_file_client(path)
    file_client.upload_data(buf.read(), overwrite=True)

    print(f"Archivo escrito en ADLS: {fs.file_system_name}/{path}")


def main():
    load_dotenv()

    # Leer config de SharePoint desde .env
    site_url   = get_env("SP_SITE_URL")
    list_title = get_env("SP_LIST_TITLE")
    username   = get_env("SP_USERNAME")
    password   = get_env("SP_PASSWORD")

    # Campos opcionales, separados por comas en .env
    raw_fields = os.getenv("SP_FIELDS")
    fields = None
    if raw_fields:
        fields = [f.strip() for f in raw_fields.split(",") if f.strip()]

    # Rutas en ADLS desde .env
    base_prefix = get_env("SP_BASE_PREFIX")
    subpath     = get_env("SP_SUBPATH")
    filename    = get_env("SP_FILENAME", required=True)

    print("Leyendo Microsoft List desde SharePoint...")
    df = fetch_list_to_df(
        site_url=site_url,
        list_title=list_title,
        username=username,
        password=password,
        fields=fields,
    )
    print(f"Filas descargadas: {len(df)}")

    print("Subiendo XLSX a ADLS Gen2...")
    upload_df_as_xlsx_to_adls(
        df=df,
        base_prefix=base_prefix,
        subpath=subpath,
        filename=filename,
    )
    print("Listo.")


if __name__ == "__main__":
    main()
