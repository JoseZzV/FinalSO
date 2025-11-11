from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field, validator
import boto3
import os
import io
import csv
from botocore.exceptions import ClientError

AWS_S3_BUCKET = os.getenv("AWS_S3_BUCKET", "my-fastapi-bucket")
S3_OBJECT_KEY = os.getenv("S3_OBJECT_KEY", "data.csv")  # solo un archivo a la vez
AWS_REGION = os.getenv("AWS_REGION", None)  # opcional

# Inicializar cliente S3 (usa credenciales de entorno o IAM role)
s3_client = boto3.client("s3", region_name=AWS_REGION) if AWS_REGION else boto3.client("s3")

app = FastAPI(title="FastAPI -> S3 CSV single-file")

from pydantic import BaseModel, Field

class Person(BaseModel):
    nombre: str = Field(min_length=1, examples=["Juan"])
    edad: int = Field(ge=0, examples=[30])
    altura: float = Field(gt=0, examples=[1.75])


    @validator("nombre")
    def strip_nombre(cls, v):
        return v.strip()

@app.post("/person", status_code=status.HTTP_201_CREATED)
def create_person(p: Person):
    """
    Recibe nombre, edad y altura (Pydantic valida).
    Guarda (sobrescribe) el archivo CSV en S3 con la nueva fila agregada.
    Comportamiento: si no existe el CSV, se crea con encabezado; si existe, se añade la fila y se sobrescribe el objeto en S3.
    """
    # Intento obtener CSV actual de S3 (si existe)
    rows = []
    header = ["nombre", "edad", "altura"]
    try:
        resp = s3_client.get_object(Bucket=AWS_S3_BUCKET, Key=S3_OBJECT_KEY)
        content = resp["Body"].read().decode("utf-8")
        reader = csv.DictReader(io.StringIO(content))
        for r in reader:
            rows.append(r)
    except ClientError as e:
        # Si no existe, lo creamos desde 0 (404)
        code = e.response.get("Error", {}).get("Code")
        if code not in ("NoSuchKey", "404", "NoSuchBucket"):
            # Errores distintos: re-lanzar
            raise HTTPException(status_code=500, detail=f"Error al leer S3: {e}")
        # Si NoSuchBucket -> error más grave
        if code == "NoSuchBucket":
            raise HTTPException(status_code=500, detail=f"Bucket {AWS_S3_BUCKET} no existe. Crea el bucket o cambia AWS_S3_BUCKET.")
    # Agregamos nueva fila (guardamos strings)
    rows.append({"nombre": p.nombre, "edad": str(p.edad), "altura": str(p.altura)})

    # Escribir CSV en memoria
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=header)
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    csv_bytes = output.getvalue().encode("utf-8")

    # Subir a S3 (sobrescribe)
    try:
        s3_client.put_object(Bucket=AWS_S3_BUCKET, Key=S3_OBJECT_KEY, Body=csv_bytes, ContentType="text/csv")
    except ClientError as e:
        raise HTTPException(status_code=500, detail=f"Error al escribir en S3: {e}")

    return {"message": "Persona guardada", "rows": len(rows)}

@app.get("/rows_count")
def rows_count():
    """
    Retorna el número de filas (excluyendo encabezado) del CSV almacenado en S3.
    Si no existe, retorna 0.
    """
    try:
        resp = s3_client.get_object(Bucket=AWS_S3_BUCKET, Key=S3_OBJECT_KEY)
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code")
        if code in ("NoSuchKey", "404"):
            return {"rows": 0}
        if code == "NoSuchBucket":
            raise HTTPException(status_code=500, detail=f"Bucket {AWS_S3_BUCKET} no existe.")
        raise HTTPException(status_code=500, detail=f"Error al leer S3: {e}")
    content = resp["Body"].read().decode("utf-8")
    reader = csv.DictReader(io.StringIO(content))
    count = sum(1 for _ in reader)
    return {"rows": count}
