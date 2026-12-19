"""Default configuration used when no user settings are available."""

from __future__ import annotations

from copy import deepcopy

DEFAULT_THEME_COLORS = {
    "default": (0, 255, 65),
    "warning": (255, 165, 0),
    "danger": (255, 0, 0),
}


DEFAULT_CORE_CONFIG = {
    "screen_width": 640,
    "screen_height": 480,
    "fps": 30,
    "startup_screen": "camera",
    "show_header": True,
    "margins": {"top": 10, "bottom": 10, "left": 10, "right": 10},
    "mqtt_host": "localhost",
    "mqtt_port": 1883,
    "mqtt_user": "",
    "mqtt_password": "",
    "frigate_topic": "frigate/events",
    "flight_topic": "flights/overhead",
    "mqtt_restart_topic": None,
    "mqtt_restart_payload": "restart",
    "camera_name": "default",
    "camera_rtsp_url": "",
    "frigate_host": "",
    "frigate_resolution": (1920, 1080),
    "bbox_delay": 0.4,
    "zoom_labels": ["person", "car"],
    "zoom_level": 2.5,
    "zoom_reset_time": 5,
    "zoom_speed": 0.08,
    "alert_zones": {"warning": ["street", "driveway"], "danger": ["porch"]},
    "mapbox_user": "",
    "mapbox_style_id": "",
    "mapbox_token": "",
    "map_latitude": 0.0,
    "map_longitude": 0.0,
    "map_radius_m": 15000,
    "map_distance_rings": 3,
    "map_radial_lines": True,
    "flight_screen_timeout": 10,
    "min_flight_altitude_ft": 1000,
    "idle_screen_list": ["camera", "neo_tracker", "eonet_globe"],
}


DEFAULT_MODULES = {
    "camera": {
        "module": "sentinel.modules.camera:CameraModule",
        "enabled": True,
        "config": {},
    },
    "radar": {
        "module": "sentinel.modules.radar:RadarModule",
        "enabled": True,
        "config": {},
    },
    "neo_tracker": {
        "module": "sentinel.modules.neo:NeoTrackerModule",
        "enabled": True,
        "config": {},
    },
    "eonet_globe": {
        "module": "sentinel.modules.eonet:EONETGlobeModule",
        "enabled": True,
        "config": {},
    },
    "orbital": {
        "module": "sentinel.modules.orbital:OrbitalModule",
        "enabled": True,
        "config": {},
    },
    "space_weather": {
        "module": "sentinel.modules.solar:SpaceWeatherModule",
        "enabled": True,
        "config": {},
    },
    "meteo": {
        "module": "sentinel.modules.meteo:MeteoModule",
        "enabled": True,
        "config": {},
    },
    "sky": {
        "module": "sentinel.modules.sky:SkyModule",
        "enabled": True,
        "config": {},
    },
    "launch": {
        "module": "sentinel.modules.launch:LaunchModule",
        "enabled": True,
        "config": {},
    },
    "watch": {
        "module": "sentinel.modules.watch:WatchModule",
        "enabled": True,
        "config": {},
    },
    "pulse": {
        "module": "sentinel.modules.pulse:PulseModule",
        "enabled": True,
        "config": {},
    },
    "home": {
        "module": "sentinel.modules.home:HomeModule",
        "enabled": True,
        "config": {},
    },
    "dsn": {
        "module": "sentinel.modules.dsn:DsnModule",
        "enabled": True,
        "config": {},
    },
    "orrery": {
        "module": "sentinel.modules.orrery:OrreryModule",
        "enabled": True,
        "config": {},
    },
    "world": {
        "module": "sentinel.modules.world:WorldModule",
        "enabled": True,
        "config": {},
    },
    "face": {
        "module": "sentinel.modules.face:FaceModule",
        "enabled": True,
        "config": {},
    },
}


DEFAULT_PRIORITIES = {
    "timeout_seconds": 15,
    "idle": {
        "cycle": ["camera", "neo_tracker", "eonet_globe", "orbital", "space_weather", "meteo", "sky", "launch", "watch", "pulse", "dsn", "orrery", "world"],
        "dwell_seconds": 20,
    },
    "rules": [
        {
            "when": {"module": "camera", "state": ["danger", "warning"]},
            "weight": 100,
            "screen": "camera",
        },
        {
            "when": {"module": "radar", "state": "air-traffic"},
            "weight": 80,
            "screen": "radar",
        },
        {
            "when": {"module": "orbital", "state": "overhead"},
            "weight": 60,
            "screen": "orbital",
        },
        {
            "when": {"module": "launch", "state": "imminent"},
            "weight": 50,
            "screen": "launch",
        },
        {
            "when": {"module": "meteo", "state": "severe"},
            "weight": 70,
            "screen": "meteo",
        },
        {
            "when": {"module": "face", "state": "present"},
            "weight": 55,
            "screen": "face",
        },
        {
            "when": {"module": "space_weather", "state": "storm"},
            "weight": 40,
            "screen": "space_weather",
        },
    ],
}


DEFAULT_SERVICES = {
    "mqtt": {
        "service": "sentinel.services.mqtt:MQTTService",
        "enabled": True,
        "config": {
            "detection_event": "services.mqtt.detection",
            "flights_event": "services.mqtt.flights",
            "restart_event": "system.restart",
            "status_event": "services.mqtt.status",
        },
    },
    "video_capture": {
        "service": "sentinel.services.video:VideoCaptureService",
        "enabled": True,
        "config": {
            "frame_event": "services.video.frame",
            "status_event": "services.video.status",
        },
    },
}


def clone_defaults():
    """
    Create deep copies of the module's default configuration structures.
    
    Returns:
        tuple: (core_config, modules, services, priorities, theme_colors)
            core_config (dict): Deep copy of DEFAULT_CORE_CONFIG.
            modules (dict): Deep copy of DEFAULT_MODULES.
            services (dict): Deep copy of DEFAULT_SERVICES.
            priorities (dict): Deep copy of DEFAULT_PRIORITIES.
            theme_colors (dict): Deep copy of DEFAULT_THEME_COLORS.
    """

    return (
        deepcopy(DEFAULT_CORE_CONFIG),
        deepcopy(DEFAULT_MODULES),
        deepcopy(DEFAULT_SERVICES),
        deepcopy(DEFAULT_PRIORITIES),
        deepcopy(DEFAULT_THEME_COLORS),
    )
