import uuid
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_with_org
from app.core.knowledge.documents import UPLOAD_PREFIX, upload_root
from app.models import Chatbot, User

router = APIRouter(tags=["uploads"])

# What ingestion can read. The name decides, because browsers disagree about types.
ALLOWED = {".pdf", ".docx", ".txt", ".md", ".markdown"}


@router.post("/uploads/{chatbot_id}", status_code=status.HTTP_201_CREATED)
def upload_file(
    chatbot_id: UUID,
    file: UploadFile,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Store a file for ingestion. Use the returned ``url`` as the source's ``uri``."""
    owned = db.query(Chatbot.id).filter(
        Chatbot.id == chatbot_id, Chatbot.organization_id == user.organization_id
    )
    if owned.first() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chatbot not found")
    extension = Path(file.filename or "").suffix.lower()
    if extension not in ALLOWED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type. Use one of: {', '.join(sorted(ALLOWED))}",
        )

    file_id = str(uuid.uuid4())
    relative = Path(str(user.organization_id)) / str(chatbot_id) / f"{file_id}{extension}"
    target = upload_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    content = file.file.read()  # RequestSizeLimitMiddleware bounds it
    target.write_bytes(content)

    return {
        "file_id": file_id,
        "filename": file.filename,
        "content_type": file.content_type,
        "size_bytes": len(content),
        "url": UPLOAD_PREFIX + relative.as_posix(),
    }
