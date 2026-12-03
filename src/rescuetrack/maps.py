from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlsplit


class PublicOSMOfflineError(ValueError):
    pass


def public_osm(url):
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host == "tile.openstreetmap.org" or host.endswith(".tile.openstreetmap.org")


def validate_tile_url(template):
    if any(marker not in template for marker in ("{z}", "{x}", "{y}")):
        raise ValueError("L’URL deve contenere {z}, {x} e {y}.")
    sample = template
    for marker, value in (("{z}", "12"), ("{x}", "1"), ("{y}", "1"), ("{s}", "a")):
        sample = sample.replace(marker, value)
    url = urlsplit(sample)
    if (url.scheme not in {"https", "http"} or not url.hostname or url.username
            or any(char.isspace() or char in "{}\\" for char in sample)):
        raise ValueError("Specificare un URL XYZ HTTP o HTTPS valido.")
    return sample


@dataclass(frozen=True)
class MapSource:
    key: str
    name: str
    online_url: str
    max_zoom: int
    attribution: str
    attribution_url: str
    offline_url: str = ""
    authorized: bool = False
    public_osm_test_confirmed: bool = False

    @property
    def download_url(self):
        return self.offline_url or self.online_url

    @property
    def cache_key(self):
        digest = sha256(self.download_url.encode()).hexdigest()[:24]
        return f"{self.key}-{digest}"

    def validate(self):
        if not self.name or not self.attribution:
            raise ValueError("Specificare il nome e l’attribuzione della mappa.")
        validate_tile_url(self.online_url)
        if self.attribution_url:
            link = urlsplit(self.attribution_url)
            if link.scheme != "https" or not link.hostname:
                raise ValueError("Il link di attribuzione deve essere un URL HTTPS.")
        if self.offline_url:
            validate_tile_url(self.offline_url)
        if (self.authorized and not self.public_osm_test_confirmed
                and public_osm(validate_tile_url(self.download_url))):
            raise PublicOSMOfflineError(
                "Il server pubblico OpenStreetMap vieta il download offline. "
                "Inserire l’URL di una fonte OpenStreetMap autorizzata."
            )


DEFAULT_MAPS = (
    MapSource("openstreetmap", "OpenStreetMap", "https://tile.openstreetmap.org/{z}/{x}/{y}.png", 19,
              "© OpenStreetMap", "https://www.openstreetmap.org/copyright"),
    MapSource("opentopomap", "OpenTopoMap", "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", 17,
              "© OpenTopoMap (CC BY-SA) · © OpenStreetMap · © SRTM", "https://opentopomap.org"),
    MapSource("freemap", "FreeMap", "https://outdoor.tiles.freemap.sk/{z}/{x}/{y}", 18,
              "© Freemap Slovakia · © OpenStreetMap", "https://www.freemap.sk"),
)
