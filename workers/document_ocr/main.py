"""Private stateless PaddleOCR worker. No upload/result persistence or PII logging."""
import hashlib,hmac,io,os
from uuid import UUID
from functools import lru_cache
from fastapi import FastAPI,File,Form,Header,HTTPException,UploadFile
from fastapi.responses import JSONResponse
from PIL import Image,UnidentifiedImageError
MAX_BYTES=10*1024*1024
ALLOWED={"image/jpeg","image/png","image/webp"}
DOC_TYPES={"insurance_card","vehicle_registration","drivers_license"}
app=FastAPI(title="Claim2Car private OCR worker",docs_url=None,redoc_url=None,openapi_url=None)
def authorize(value):
 expected=os.environ.get("C2C_OCR_SERVICE_TOKEN","")
 if len(expected)<43: raise HTTPException(503,detail={"code":"OCR_SERVICE_AUTH_NOT_CONFIGURED"},headers={"Cache-Control":"no-store"})
 if not isinstance(value,str) or not hmac.compare_digest(value,"Bearer "+expected): raise HTTPException(401,detail={"code":"UNAUTHORIZED"},headers={"Cache-Control":"no-store","WWW-Authenticate":"Bearer"})
@lru_cache(maxsize=1)
def engine():
 from paddleocr import PaddleOCR
 return PaddleOCR(use_doc_orientation_classify=False,use_doc_unwarping=False,use_textline_orientation=False)
@app.get("/health/live")
def live(): return JSONResponse({"status":"alive"},headers={"Cache-Control":"no-store"})
@app.get("/health/ready")
def ready():
 try:
  engine()
 except Exception:
  return JSONResponse({"status":"not_ready","code":"OCR_ENGINE_INITIALIZATION_FAILED"},status_code=503,headers={"Cache-Control":"no-store"})
 return JSONResponse({"status":"ready","engine":"PaddleOCR","engine_version":"3.8.0"},headers={"Cache-Control":"no-store"})
@app.post("/v1/ocr")
async def ocr(file:UploadFile=File(...),artifact_id:str=Form(...,min_length=1,max_length=128),session_id:str=Form(...,min_length=1,max_length=128),document_type:str=Form(...),side:str=Form(...),authorization:str|None=Header(default=None)):
 authorize(authorization)
 if document_type not in DOC_TYPES or side not in {"front","back","single"}:
  raise HTTPException(422,detail={"code":"INVALID_DOCUMENT_CLASSIFICATION"},headers={"Cache-Control":"no-store"})
 try:
  UUID(artifact_id); UUID(session_id)
 except (ValueError,TypeError,AttributeError):
  raise HTTPException(422,detail={"code":"INVALID_DOCUMENT_BINDING"},headers={"Cache-Control":"no-store"}) from None
 if file.content_type not in ALLOWED: raise HTTPException(415,detail={"code":"UNSUPPORTED_DOCUMENT_MEDIA_TYPE"},headers={"Cache-Control":"no-store"})
 raw=await file.read(MAX_BYTES+1)
 if not raw or len(raw)>MAX_BYTES: raise HTTPException(413 if len(raw)>MAX_BYTES else 400,detail={"code":"DOCUMENT_SIZE_INVALID"},headers={"Cache-Control":"no-store"})
 try:
  with Image.open(io.BytesIO(raw)) as image:
   if image.format not in {"JPEG","PNG","WEBP"} or image.width*image.height>25_000_000: raise ValueError()
   image.verify()
  import cv2,numpy as np
  decoded=cv2.imdecode(np.frombuffer(raw,dtype=np.uint8),cv2.IMREAD_COLOR)
  if decoded is None: raise ValueError()
 except (UnidentifiedImageError,OSError,ValueError,ImportError): raise HTTPException(422,detail={"code":"INVALID_DOCUMENT_IMAGE"},headers={"Cache-Control":"no-store"}) from None
 try:
  results=engine().predict(decoded); blocks=[]
  for page,result in enumerate(results):
   texts=result.get("rec_texts",[]); scores=result.get("rec_scores",[]); boxes=result.get("rec_boxes",[])
   if not(len(texts)==len(scores)==len(boxes)): raise ValueError()
   for text,score,box in zip(texts,scores,boxes):
    coords=[int(v) for v in box.tolist()]
    if len(coords)!=4: raise ValueError()
    blocks.append({"page_index":page,"text":str(text),"confidence":float(score),"bbox_xyxy_pixels":coords})
 except Exception: raise HTTPException(503,detail={"code":"OCR_PROCESSING_UNAVAILABLE"},headers={"Cache-Control":"no-store"}) from None
 return JSONResponse({"status":"OCR_COMPLETED","engine":"PaddleOCR","engine_version":"3.8.0","artifact_id":artifact_id,"session_id":session_id,"document_type":document_type,"side":side,"source_sha256":hashlib.sha256(raw).hexdigest(),"source_byte_length":len(raw),"text_blocks":blocks,"field_extraction_status":"NOT_PERFORMED","identity_verification_status":"NOT_PERFORMED","document_authenticity_status":"NOT_ESTABLISHED","retention":"NO_UPLOAD_OR_RESULT_PERSISTENCE_IN_WORKER","review_required":True},headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
