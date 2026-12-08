"""OpenCV descriptive image metrics. Never rewrites originals or issues quality verdicts."""
import hashlib
MAX_IMAGE_BYTES=10*1024*1024
MAX_IMAGE_PIXELS=25_000_000
class OpenCVQualityError(ValueError):
 def __init__(self,code): super().__init__(code); self.code=code
def analyze_image_quality(raw:bytes)->dict:
 if not isinstance(raw,bytes) or not raw: raise OpenCVQualityError("EMPTY_IMAGE")
 if len(raw)>MAX_IMAGE_BYTES: raise OpenCVQualityError("IMAGE_TOO_LARGE")
 try:
  import cv2
  import numpy as np
 except ImportError as exc: raise OpenCVQualityError("OPENCV_RUNTIME_NOT_INSTALLED") from exc
 image=cv2.imdecode(np.frombuffer(raw,dtype=np.uint8),cv2.IMREAD_COLOR)
 if image is None: raise OpenCVQualityError("UNSUPPORTED_OR_INVALID_IMAGE")
 height,width=image.shape[:2]
 if width<32 or height<32: raise OpenCVQualityError("IMAGE_DIMENSIONS_TOO_SMALL")
 if width*height>MAX_IMAGE_PIXELS: raise OpenCVQualityError("IMAGE_PIXEL_LIMIT_EXCEEDED")
 gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
 return {"status":"DESCRIPTIVE_METRICS_AVAILABLE","method":"opencv_laplacian_histogram_v1","engine_version":cv2.__version__,"image":{"sha256":hashlib.sha256(raw).hexdigest(),"byte_length":len(raw),"width":width,"height":height},"metrics":{"laplacian_variance":float(cv2.Laplacian(gray,cv2.CV_64F).var()),"grayscale_mean_0_255":float(gray.mean()),"clipped_dark_fraction":float(np.count_nonzero(gray<=5)/gray.size),"clipped_bright_fraction":float(np.count_nonzero(gray>=250)/gray.size)},"interpretation":"Image-space descriptors only. No universal pass/fail threshold; thresholds require target-device and capture-slot qualification.","physical_measurements":False,"damage_confirmation":False,"original_bytes_modified":False}
