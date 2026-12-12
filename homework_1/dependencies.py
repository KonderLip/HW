from repositories.moderation import ModerationRepository
from services.moderation import ModerationService


def get_moderation_service() -> ModerationService:
    return ModerationService(ModerationRepository())
