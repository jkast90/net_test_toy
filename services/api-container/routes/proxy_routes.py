"""
Container Proxy Routes
Proxies requests to daemon/host containers
"""

import logging
from collections.abc import Callable
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response

logger = logging.getLogger(__name__)

PROXY_METHODS = ["GET", "POST", "PUT", "DELETE", "PATCH"]


def setup_proxy_routes(
    app: FastAPI, http_client: httpx.AsyncClient, get_config_func: Callable[[Request], dict[str, Any]]
) -> None:
    """Setup proxy routes with HTTP client and config function dependencies"""

    async def proxy_to_monitoring(path: str, request: Request) -> Any:
        """
        Proxy endpoint that forwards requests to the monitoring service.
        Route format: /proxy/monitoring/{original_path}

        Example:
          UI calls: http://localhost:5010/proxy/monitoring/triggered_events
          Container Manager finds monitoring URL from config
          Container Manager proxies to: http://localhost:5002/triggered_events
        """
        try:
            # Get container info from our config
            config_data = get_config_func(request)

            # Get monitoring URL from config
            monitoring_url = config_data.get("monitoring", {}).get("url")

            if not monitoring_url:
                raise HTTPException(
                    status_code=404,
                    detail="Monitoring service not configured. Please ensure the monitoring container is running.",
                )

            # Remove trailing slash from monitoring_url if present
            monitoring_url = monitoring_url.rstrip("/")

            # Build the target URL
            target_url = f"{monitoring_url}/{path}"
            if request.url.query:
                target_url += f"?{request.url.query}"

            logger.info(f"[MonitoringProxy] Proxying {request.method} /monitoring/{path} -> {target_url}")

            # Get request body if present
            body = await request.body() if request.method in ["POST", "PUT", "PATCH"] else None

            # Forward the request
            response = await http_client.request(
                method=request.method,
                url=target_url,
                content=body,
                headers={k: v for k, v in request.headers.items() if k.lower() not in ["host", "content-length"]},
            )

            # Return the response
            return Response(
                content=response.content,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.headers.get("content-type"),
            )

        except httpx.HTTPError as e:
            logger.error(f"[MonitoringProxy] HTTP error proxying to monitoring: {e}")
            raise HTTPException(
                status_code=502, detail=f"Failed to proxy request to monitoring service: {str(e)}"
            ) from e
        except Exception as e:
            logger.error(f"[MonitoringProxy] Error proxying to monitoring: {e}")
            raise HTTPException(status_code=500, detail=f"Proxy error: {str(e)}") from e

    # One route per method: a single multi-method route gives every method the same
    # OpenAPI operation id, which FastAPI warns about.
    for proxy_method in PROXY_METHODS:
        app.add_api_route("/proxy/monitoring/{path:path}", proxy_to_monitoring, methods=[proxy_method])

    async def proxy_to_container(container_name: str, path: str, request: Request) -> Any:
        """
        Proxy endpoint that forwards requests to daemon/host containers managed by this Container Manager.
        Route format: /proxy/{container_name}/{original_path}

        Example:
          UI calls: http://localhost:5010/proxy/gobgp1/bgp/peers
          Container Manager finds gobgp1's URL from its config
          Container Manager proxies to: http://localhost:50001/bgp/peers

        This allows the UI to connect only to the Container Manager,
        and the Container Manager handles all daemon/host communication.
        """
        try:
            # Get container info from our config
            config_data = get_config_func(request)

            container_found = False

            # Check daemons first
            for daemon in config_data.get("daemons", []):
                if daemon["name"] == container_name:
                    container_found = True
                    break

            # If not found in daemons, check hosts
            if not container_found:
                for host in config_data.get("hosts", []):
                    if host["name"] == container_name:
                        container_found = True
                        break

            if not container_found:
                available = [d["name"] for d in config_data.get("daemons", [])] + [
                    h["name"] for h in config_data.get("hosts", [])
                ]
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Container '{container_name}' not found in this topology. Available containers: {available}"
                    ),
                )

            # Use Docker internal networking directly - container name resolves via Docker DNS
            # This is more reliable than trying to route through host.docker.internal
            # All daemon/host containers run the unified API on port 5000
            container_url = f"http://{container_name}:5000"

            # Build the target URL
            target_url = f"{container_url}/{path}"
            if request.url.query:
                target_url += f"?{request.url.query}"

            logger.info(f"[ContainerProxy] Proxying {request.method} {container_name}/{path} -> {target_url}")

            # Get request body if present
            body = await request.body() if request.method in ["POST", "PUT", "PATCH"] else None

            # Forward the request
            response = await http_client.request(
                method=request.method,
                url=target_url,
                content=body,
                headers={k: v for k, v in request.headers.items() if k.lower() not in ["host", "content-length"]},
            )

            # Return the response
            return Response(
                content=response.content,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.headers.get("content-type"),
            )

        except httpx.HTTPError as e:
            logger.error(f"[ContainerProxy] HTTP error proxying to {container_name}: {e}")
            raise HTTPException(status_code=502, detail=f"Failed to proxy request to container: {str(e)}") from e
        except Exception as e:
            logger.error(f"[ContainerProxy] Error proxying to {container_name}: {e}")
            raise HTTPException(status_code=500, detail=f"Proxy error: {str(e)}") from e

    for proxy_method in PROXY_METHODS:
        app.add_api_route("/proxy/{container_name}/{path:path}", proxy_to_container, methods=[proxy_method])
