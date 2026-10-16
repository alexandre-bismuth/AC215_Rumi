"""Shared test helpers. pytest loads this file automatically."""

import pytest
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from transformers import PreTrainedTokenizerFast


@pytest.fixture
def word_tokenizer():
    """A tokenizer built in memory: one token per word or punctuation mark.

    It stands in for the Qwen tokenizer, which would need a download from Hugging Face
    in every test run (and fail whenever Hugging Face is down).
    """
    tok = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tok.pre_tokenizer = Whitespace()
    fast = PreTrainedTokenizerFast(tokenizer_object=tok, unk_token="[UNK]")
    return HuggingFaceTokenizer(tokenizer=fast, max_tokens=512)
