from app.config import Settings


def test_example_configuration_can_be_loaded_with_unknown_price():
    config = Settings(_env_file="../.env.example")
    assert config.embedding_price_per_million_tokens is None
    assert config.generation_model == "deepseek-v4-flash"
    assert config.embedding_model == "qwen3.7-text-embedding"
    assert config.embedding_dimensions == 1024
    assert not config.configured("generation")
    assert not config.configured("embedding")
