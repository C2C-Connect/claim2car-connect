"""Database-event contract tests for consent and HMAC vehicle references."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import base64
import hashlib
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from psycopg.pq import TransactionStatus
from uuid import UUID

from app.artifact_storage import ArtifactStorageUnavailable, OriginalByteStore
from app.evidence_manifest import LEGACY_CANONICAL_SLOTS as CANONICAL_SLOTS
from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL, HISTORICAL_16_V1_CAPTURE_PROTOCOL, LEGACY_CAPTURE_PROTOCOL, resolve_capture_protocol
from database.capture_evidence import CaptureEvidenceService, OriginalArtifactDeletionPending, load_disclosure_contract
from database.evidence_spine import EvidenceSpineService
from database.capture_sessions import (
    CaptureAuthorizationError, CaptureSession, CaptureSessionConflict, CaptureSessionStore,
)

# NOTE: Full file restored in follow-up if truncated. See local branch tow-operator-spine-p1.
