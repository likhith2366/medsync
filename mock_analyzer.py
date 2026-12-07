import os, tempfile
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from core.hdf import generate
app=FastAPI(title='Synthetic HDF5 analyzer')
class Manifest(BaseModel):
    parameters:dict=Field(default_factory=dict)
    schema_version:int=1
    run_id:str=Field(max_length=80)
    algorithm_id:str=Field(max_length=80)
    model_version:str=Field(max_length=20)
    image_id:str=Field(max_length=80)
    source_checksum:str=Field(pattern='^[a-f0-9]{64}$')
@app.post('/analyze')
def analyze(manifest:Manifest,authorization:str=Header(default='')):
    if authorization!='Bearer '+os.environ.get('ANALYZER_TOKEN','local-analyzer-demo'): raise HTTPException(403)
    fd,path=tempfile.mkstemp(suffix='.h5');os.close(fd)
    generate(path,manifest.model_dump())
    return FileResponse(path,media_type='application/x-hdf5',background=BackgroundTask(lambda:Path(path).unlink(missing_ok=True)))
