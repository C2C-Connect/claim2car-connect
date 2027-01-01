from __future__ import annotations
import io
import pytest
from PIL import Image
from app.vision.opencv_quality import OpenCVQualityError, analyze_image_quality

def jpeg_bytes():
    image=Image.new("RGB",(320,240),(128,128,128))
    output=io.BytesIO()
    image.save(output,format="JPEG",quality=92)
    return output.getvalue()

def test_quality_analysis_is_descriptive_and_preserves_source_bytes():
    raw=jpeg_bytes()
    original=bytes(raw)
    result=analyze_image_quality(raw)
    assert result["status"]=="DESCRIPTIVE_METRICS_AVAILABLE"
    assert result["method"]=="opencv_laplacian_histogram_v1"
    assert result["engine_version"]
    assert result["image"]["width"]==320
    assert result["image"]["height"]==240
    assert len(result["image"]["sha256"])==64
    assert 0<=result["metrics"]["clipped_dark_fraction"]<=1
    assert 0<=result["metrics"]["clipped_bright_fraction"]<=1
    assert result["physical_measurements"] is False
    assert result["damage_confirmation"] is False
    assert result["original_bytes_modified"] is False
    assert raw==original

@pytest.mark.parametrize(("raw","code"),[
    (b"","EMPTY_IMAGE"),
    (b"x"*(10*1024*1024+1),"IMAGE_TOO_LARGE"),
    (b"not-an-image","UNSUPPORTED_OR_INVALID_IMAGE"),
])
def test_invalid_images_fail_closed(raw,code):
    with pytest.raises(OpenCVQualityError,match=code):
        analyze_image_quality(raw)
