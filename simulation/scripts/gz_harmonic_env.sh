# shellcheck shell=bash
# Select Gazebo Harmonic (gz-sim 8) when Gazebo Jetty (gz-sim 10) is also installed.
#
#   source simulation/scripts/gz_harmonic_env.sh
#
# The `gz` front end runs the newest library it finds in GZ_CONFIG_PATH, and PX4's
# px4-rc.gzsim invokes plain `gz sim`. Pointing GZ_CONFIG_PATH at only the Harmonic CLI
# configuration makes both PX4 and ARGUS scripts run Harmonic. GZ_DISTRO=harmonic makes
# PX4's CMake link its Gazebo plugins against Harmonic libraries.
# Jetty stays installed and remains the default outside this environment.

ARGUS_GZ_HARMONIC_CONFIG="${ARGUS_DEPS:-$HOME/argus-deps}/gz-harmonic-config"
_argus_harmonic_yaml=(
  fuel9 gui8 launch7 model8 msgs10 plugin2 sdformat14 sim8
  transport13 transportlog13 transportparam13
)

mkdir -p "$ARGUS_GZ_HARMONIC_CONFIG"
rm -f "$ARGUS_GZ_HARMONIC_CONFIG"/*.yaml
for _name in "${_argus_harmonic_yaml[@]}"; do
  if [[ ! -f "/usr/share/gz/$_name.yaml" ]]; then
    echo "gz_harmonic_env: missing /usr/share/gz/$_name.yaml (is gz-harmonic installed?)" >&2
    return 1 2>/dev/null || exit 1
  fi
  ln -s "/usr/share/gz/$_name.yaml" "$ARGUS_GZ_HARMONIC_CONFIG/$_name.yaml"
done
unset _name _argus_harmonic_yaml

export GZ_CONFIG_PATH="$ARGUS_GZ_HARMONIC_CONFIG"
export GZ_DISTRO=harmonic

_argus_gz_versions="$(gz sim --versions 2>/dev/null | tr '\n' ' ')"
if [[ ! "$_argus_gz_versions" =~ ^8\.[0-9]+\.[0-9]+\ $ ]]; then
  echo "gz_harmonic_env: expected only gz-sim 8.x, got: ${_argus_gz_versions:-nothing}" >&2
  unset _argus_gz_versions
  return 1 2>/dev/null || exit 1
fi
unset _argus_gz_versions
