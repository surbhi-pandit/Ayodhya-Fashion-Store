"""Automated Product Image Discovery, Validation, Processing & Management for Kova Store."""

from .providers import (
    BaseImageSearchProvider,
    ConfigurationError,
    ImageSearchCandidate,
    ImageSearchError,
    RateLimitError,
    SerpApiImageProvider,
    get_image_search_provider,
)
from .query_builder import ProductQueryProfile, build_product_query
from .matcher import MatchEvaluation, evaluate_candidate
from .processor import (
    ImageProcessingError,
    ProcessedImage,
    compute_dhash,
    download_and_process_image,
    hamming_distance,
    is_duplicate_hash,
    safe_cleanup_file,
    safe_filename,
)
from .service import ProductImageAutomationService, ProductProcessResult, generate_reports

__all__ = [
    'BaseImageSearchProvider',
    'ConfigurationError',
    'ImageProcessingError',
    'ImageSearchCandidate',
    'ImageSearchError',
    'MatchEvaluation',
    'ProcessedImage',
    'ProductImageAutomationService',
    'ProductProcessResult',
    'ProductQueryProfile',
    'RateLimitError',
    'SerpApiImageProvider',
    'build_product_query',
    'compute_dhash',
    'download_and_process_image',
    'evaluate_candidate',
    'generate_reports',
    'get_image_search_provider',
    'hamming_distance',
    'is_duplicate_hash',
    'safe_cleanup_file',
    'safe_filename',
]
