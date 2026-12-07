# 0BSD (BSD Zero Clause)

"""Keys and components the Android config snapshot is allowed to track.

Everything not listed here is deliberately left out of the tracked snapshot.
That keeps device identifiers such as ``android_id`` and ``bluetooth_address``,
runtime permission state, vendor counters, and per-network secrets out of git.
It also keeps the snapshot small: only settings that are useful to replay after
a fresh install are tracked.
"""

from __future__ import annotations

# Settings that are stable across boots, meaningful to a person, and safe to
# apply with ``settings put``. Missing keys are skipped at capture time.
SETTINGS: dict[str, tuple[str, ...]] = {
    "system": (
        "accelerometer_rotation",
        "charging_sounds_enabled",
        "charging_vibration_enabled",
        "display_color_mode",
        "dtmf_tone",
        "dtmf_tone_type",
        "font_scale",
        "haptic_feedback_disable",
        "haptic_feedback_enabled",
        "haptic_feedback_intensity",
        "keyboard_vibration_enabled",
        "lockscreen_sounds_enabled",
        "notification_light_pulse",
        "peak_refresh_rate",
        "pointer_speed",
        "screen_brightness_mode",
        "screen_off_timeout",
        "sound_effects_enabled",
        "status_bar_show_battery_percent",
        "time_12_24",
        "vibrate_in_silent",
        "vibrate_on",
    ),
    "secure": (
        "accessibility_display_inversion_enabled",
        "accessibility_display_magnification_enabled",
        "accessibility_enabled",
        "accessibility_shortcut_target_service",
        "adaptive_sleep",
        "assistant",
        "autofill_service",
        "backup_enabled",
        "clock_seconds",
        "color_scheme",
        "credential_service",
        "default_input_method",
        "default_voice_input_method",
        "double_tap_to_sleep",
        "double_tap_to_wake",
        "enabled_accessibility_services",
        "enabled_input_methods",
        "enabled_notification_listeners",
        "high_text_contrast_enabled",
        "icon_blacklist",
        "install_non_market_apps",
        "location_mode",
        "lock_screen_allow_private_notifications",
        "lock_screen_lock_after_timeout",
        "lock_screen_show_notifications",
        "lock_screen_show_silent_notifications",
        "navigation_mode",
        "notification_badging",
        "notification_bubbles",
        "notification_history_enabled",
        "show_ime_with_hard_keyboard",
        "show_notification_snooze",
        "sysui_qs_tiles",
        "tts_default_pitch",
        "tts_default_rate",
        "tts_default_synth",
        "voice_interaction_service",
    ),
    "global": (
        "animator_duration_scale",
        "app_standby_enabled",
        "auto_time",
        "auto_time_zone",
        "ble_scan_always_enabled",
        "cached_apps_freezer",
        "default_install_location",
        "default_restrict_background_data",
        "heads_up_notifications_enabled",
        "network_recommendations_enabled",
        "private_dns_mode",
        "transition_animation_scale",
        "wifi_scan_always_enabled",
        "window_animation_scale",
    ),
}

# Default-app roles worth restoring. The RoleManager rejects unknown roles, so
# older Android releases simply skip the ones they do not have.
ROLES: tuple[str, ...] = (
    "android.app.role.ASSISTANT",
    "android.app.role.BROWSER",
    "android.app.role.CALL_REDIRECTION",
    "android.app.role.CALL_SCREENING",
    "android.app.role.DIALER",
    "android.app.role.EMERGENCY",
    "android.app.role.HOME",
    "android.app.role.NOTES",
    "android.app.role.SMS",
    "android.app.role.SYSTEM_WELLBEING",
    "android.app.role.WALLET",
    "android.app.role.WELLBEING",
)

# Settings replayed by a dedicated command instead of ``settings put``.
MANAGED_SETTINGS: frozenset[tuple[str, str]] = frozenset(
    {("secure", "sysui_qs_tiles")}
)
