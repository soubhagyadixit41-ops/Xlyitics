from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.api.deps import get_templates
from app.services.dataset_service import DatasetService

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def read_index(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates),
):
    """Render the homepage / upload portal."""
    return templates.TemplateResponse(request=request, name="index.html")


@router.get("/dashboard", response_class=HTMLResponse)
def read_dashboard(
    request: Request,
    file_id: str,
    templates: Jinja2Templates = Depends(get_templates),
):
    """Render the interactive dashboard shell; data endpoints enforce ownership."""
    DatasetService.parse_uuid(file_id)
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"file_id": file_id},
    )
