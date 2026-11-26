# shellcheck shell=bash
# Pick the GPU Gazebo renders with (M2-RES01, #85). Source after gz_harmonic_env.sh:
#
#   source simulation/scripts/gpu_render_env.sh
#
# On WSL2, Mesa reaches Windows GPUs through D3D12 (/dev/dxg). Without this, Gazebo's OGRE2
# renderer falls back to llvmpipe, which is software rendering on the CPU. The owner-approved
# default is the NVIDIA GPU. ARGUS_RENDER_ADAPTER=AMD selects the integrated GPU (the
# fallback); ARGUS_RENDER_ADAPTER=cpu forces software rendering. Outside WSL nothing changes.
#
# ARGUS_GZ_RENDER_PLUGIN is the Harmonic OGRE2 plugin. Pass it explicitly
# (--render-engine-gui / --render-engine-server) because, with Gazebo Jetty also installed,
# `ogre2` resolves to Jetty's plugin: the GUI then fails to start and server-side camera
# rendering crashes.

ARGUS_RENDER_ADAPTER="${ARGUS_RENDER_ADAPTER:-NVIDIA}"
export ARGUS_RENDER_ADAPTER

for _argus_plugin in /usr/lib/*/gz-rendering-8/engine-plugins/libgz-rendering8-ogre2.so; do
  [[ -f "$_argus_plugin" ]] && export ARGUS_GZ_RENDER_PLUGIN="$_argus_plugin" && break
done
unset _argus_plugin

if [[ "$ARGUS_RENDER_ADAPTER" == cpu ]]; then
  export LIBGL_ALWAYS_SOFTWARE=1
  unset GALLIUM_DRIVER MESA_D3D12_DEFAULT_ADAPTER_NAME
elif [[ -e /dev/dxg ]]; then
  export GALLIUM_DRIVER=d3d12
  export MESA_D3D12_DEFAULT_ADAPTER_NAME="$ARGUS_RENDER_ADAPTER"
  unset LIBGL_ALWAYS_SOFTWARE
fi
