from storyloom.config import ImageConfig, StoryConfig
from storyloom.providers.base import ImageProvider
from storyloom.providers.image.demo import DemoImageProvider
from storyloom.providers.image.none import NoneImageProvider


def create_image(config: ImageConfig, story_config: StoryConfig | None = None) -> ImageProvider:
    if config.provider == "none":
        return NoneImageProvider()
    if config.provider == "demo":
        return DemoImageProvider()
    if config.provider == "comfyui":
        from storyloom.providers.image.comfyui import ComfyUIProvider

        if story_config is None:
            raise ValueError("ComfyUI requires the complete application configuration")
        return ComfyUIProvider(config, story_config)
    if config.provider == "a1111":
        from storyloom.providers.image.a1111 import A1111Provider

        return A1111Provider(config)
    if config.provider == "openai":
        from storyloom.providers.image.openai import OpenAICompatibleImageProvider

        return OpenAICompatibleImageProvider(config)
    raise ValueError(f"Unsupported image provider: {config.provider}")
