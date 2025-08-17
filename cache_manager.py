import json
import os
import time
from typing import Dict, Any, Optional
import hashlib

class VideoInfoCache:
    def __init__(self, cache_dir: str = "cache", cache_duration: int = None):
        """
        Initialize cache manager
        
        Args:
            cache_dir: Directory to store cache files
            cache_duration: Cache duration in seconds (default: env VIDEO_CACHE_TTL_SECONDS or 3600)
        """
        self.cache_dir = cache_dir
        if cache_duration is None:
            try:
                self.cache_duration = int(os.getenv("VIDEO_CACHE_TTL_SECONDS", "3600"))
            except Exception:
                self.cache_duration = 3600
        else:
            self.cache_duration = cache_duration
        os.makedirs(cache_dir, exist_ok=True)
    
    def _get_cache_key(self, url: str) -> str:
        """Generate cache key from URL"""
        return hashlib.md5(url.encode()).hexdigest()
    
    def _get_cache_path(self, cache_key: str) -> str:
        """Get cache file path"""
        return os.path.join(self.cache_dir, f"{cache_key}.json")
    
    def get(self, url: str) -> Optional[Dict[str, Any]]:
        """Get cached video info if available and not expired"""
        try:
            cache_key = self._get_cache_key(url)
            cache_path = self._get_cache_path(cache_key)
            
            if not os.path.exists(cache_path):
                return None
            
            with open(cache_path, 'r', encoding='utf-8') as f:
                cache_data = json.load(f)
            
            # Check if cache is expired
            if time.time() - cache_data.get('timestamp', 0) > self.cache_duration:
                os.remove(cache_path)
                return None
            
            return cache_data.get('data')
            
        except Exception:
            return None
    
    def set(self, url: str, data: Dict[str, Any]) -> None:
        """Cache video info"""
        try:
            cache_key = self._get_cache_key(url)
            cache_path = self._get_cache_path(cache_key)
            
            cache_data = {
                'timestamp': time.time(),
                'url': url,
                'data': data
            }
            
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(cache_data, f, ensure_ascii=False, indent=2)
                
        except Exception:
            pass  # Fail silently if caching fails
    
    def clear_expired(self) -> int:
        """Clear expired cache entries and return count of cleared items"""
        cleared = 0
        try:
            for filename in os.listdir(self.cache_dir):
                if filename.endswith('.json'):
                    cache_path = os.path.join(self.cache_dir, filename)
                    try:
                        with open(cache_path, 'r', encoding='utf-8') as f:
                            cache_data = json.load(f)
                        
                        if time.time() - cache_data.get('timestamp', 0) > self.cache_duration:
                            os.remove(cache_path)
                            cleared += 1
                    except Exception:
                        # Remove corrupted cache files
                        os.remove(cache_path)
                        cleared += 1
        except Exception:
            pass
        
        return cleared

    def clear_all(self) -> int:
        """Clear all cache files. Returns number of files removed."""
        removed = 0
        try:
            for filename in os.listdir(self.cache_dir):
                if filename.endswith('.json'):
                    try:
                        os.remove(os.path.join(self.cache_dir, filename))
                        removed += 1
                    except Exception:
                        pass
        except Exception:
            pass
        return removed

    def delete(self, url: str) -> bool:
        """Delete a specific URL's cache entry. Returns True if deleted."""
        try:
            cache_key = self._get_cache_key(url)
            cache_path = self._get_cache_path(cache_key)
            if os.path.exists(cache_path):
                os.remove(cache_path)
                return True
            return False
        except Exception:
            return False

# Global cache instance
video_cache = VideoInfoCache()
