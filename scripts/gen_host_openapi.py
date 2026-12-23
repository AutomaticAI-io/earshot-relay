"""Print the host map/event OpenAPI document without opening any stores."""
import json
from types import SimpleNamespace

from earshot_maps.map_api import host_app

if __name__ == "__main__":
    print(json.dumps(host_app(SimpleNamespace()).openapi(), indent=2, sort_keys=True))
