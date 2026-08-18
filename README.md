# Persistent SSD prompt cache with Lemonade on Strix Halo / Linux

This branch adds a persistent, SSD-backed prompt cache to `llama-server`. It is
intended to run behind Lemonade (`lemond`) on a Linux Strix Halo machine using
the Vulkan backend. Lemonade continues to manage models and serve its normal
OpenAI-compatible API; it launches this branch's `llama-server` executable.

The cache saves compatible prompt/KV state under `/models/cache`, so repeated
requests can reuse long prompt prefixes after model or service restarts.

## What this guide installs

The setup deliberately separates the source checkout, build output, service,
and cache:

| Path | Owner / purpose |
| --- | --- |
| `~/src/llama.cpp` | Your source checkout; edit and pull here. |
| `/srv/lemonade/llama-cpp-ssd` | Vulkan build output; owned by your login user and readable by `lemond`. |
| `/models/cache` | Persistent prompt cache; keep this on a ZFS dataset excluded from automatic snapshots. |
| `/var/lib/lemonade` | Lemonade's own state; do not put the SSD cache here if it is snapshotted. |

`lemond` runs as the `lemonade` system user. It needs to execute the built
server and read the shared libraries, while your normal user needs to rebuild
them. The one-time setup below arranges that without exposing your home
directory to the service.

## Prerequisites

- Linux on AMD Strix Halo with a working Vulkan driver.
- Lemonade 11.6 or later installed as the `lemond.service` system service.
- A ZFS-backed `/models/cache` that is excluded from your automatic snapshot
  policy. Verify the dataset policy if you use `zfs-auto-snapshot`:

  ```bash
  zfs get com.sun:auto-snapshot "$(findmnt -no SOURCE -T /models)"
  ```

- Enough free space for the model and cache. The commands below cap the cache
  at 128 GiB.

## 1. One-time system setup

Run this block once as your normal login user. It contains all commands that
need `sudo`; subsequent rebuilds do not need it.

```bash
sudo apt update
sudo apt install -y acl build-essential ccache cmake git glslc libvulkan-dev ninja-build pkg-config

# A service-visible build directory.  The setgid bit keeps generated files in
# the lemonade group, while your user remains the directory owner.
sudo install -d -o "$USER" -g lemonade -m 2775 /srv/lemonade/llama-cpp-ssd

# The cache belongs to your storage layout.  Give only the lemond account
# explicit access, including access inherited by files it creates later.
sudo install -d -o "$USER" -g "$(id -gn)" -m 0775 /models/cache
sudo setfacl -m u:lemonade:rwx,d:u:lemonade:rwx /models/cache

# Lemonade should already be enabled after package installation.  Start it now
# so its CLI can update the live configuration later in this guide.
sudo systemctl enable --now lemond
```

Confirm the service account can use both locations:

```bash
sudo -u lemonade test -r /models/cache
sudo -u lemonade test -w /models/cache
sudo -u lemonade test -x /srv/lemonade/llama-cpp-ssd
```

Do not build into `/home` and then point `lemond` at that build: the packaged
service uses `ProtectHome=yes`, so it cannot access home directories.

## 2. Clone this branch

This local branch has no GitHub fork remote configured yet. Replace the
placeholder below with the GitHub URL of a fork that contains
`feature/ssd-prompt-cache` before publishing or using this guide remotely.

```bash
export LLAMA_CPP_SSD_FORK_URL='https://github.com/<YOUR-GITHUB-USER>/llama.cpp-ssd-cache.git'

mkdir -p "$HOME/src"
git clone --branch feature/ssd-prompt-cache "$LLAMA_CPP_SSD_FORK_URL" "$HOME/src/llama.cpp"
cd "$HOME/src/llama.cpp"
```

If you already cloned the repository, use that checkout instead:

```bash
cd /path/to/llama.cpp
git switch feature/ssd-prompt-cache
```

## 3. Build the Vulkan server in the service-visible directory

The build directory is intentionally `/srv/lemonade/llama-cpp-ssd`. Building
there gives `llama-server` a runtime library path that `lemond` can use, while
you can rebuild it normally as your own user.

```bash
cmake -S "$HOME/src/llama.cpp" -B /srv/lemonade/llama-cpp-ssd -G Ninja \
  -DGGML_VULKAN=ON \
  -DLLAMA_BUILD_SERVER=ON \
  -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_UI=OFF

cmake --build /srv/lemonade/llama-cpp-ssd --target llama-server --parallel "$(nproc)"

/srv/lemonade/llama-cpp-ssd/bin/llama-server --version
/srv/lemonade/llama-cpp-ssd/bin/llama-server --help | grep -- '--cache-ssd'
```

`LLAMA_BUILD_UI=OFF` avoids building llama.cpp's embedded web UI because
Lemonade provides the UI. It also keeps this deployment free of Node.js build
requirements.

## 4. Configure Lemonade

Use the **executable path**, not its containing directory. Lemonade 11.6
expects the explicit executable path for a custom binary.

```bash
lemonade config set llamacpp.backend=vulkan
lemonade config set llamacpp.vulkan_bin=/srv/lemonade/llama-cpp-ssd/bin/llama-server
lemonade config set 'llamacpp.vulkan_args=--cache-ssd-dir /models/cache --cache-ssd-maxsize 131072'
```

The final argument means:

- `--cache-ssd-dir /models/cache` — persist prompt-state files outside the
  Lemonade state dataset.
- `--cache-ssd-maxsize 131072` — retain at most 128 GiB of entries.

Always restart `lemond` after changing its custom binary or arguments:

```bash
sudo systemctl restart lemond
sudo systemctl status lemond --no-pager
```

Verify the active configuration:

```bash
curl -sS http://127.0.0.1:13305/v1/params | jq '.llamacpp'
```

The expected values include:

```json
{
  "backend": "vulkan",
  "vulkan_bin": "/srv/lemonade/llama-cpp-ssd/bin/llama-server",
  "vulkan_args": "--cache-ssd-dir /models/cache --cache-ssd-maxsize 131072"
}
```

Load a GGUF model from the Lemonade GUI or CLI. The first compatible prompt
fills the SSD cache; later requests with a matching prefix can restore it.

## Routine update and rebuild

After the one-time setup, rebuilding is just:

```bash
cd "$HOME/src/llama.cpp"
git pull --ff-only

cmake -S . -B /srv/lemonade/llama-cpp-ssd -G Ninja \
  -DGGML_VULKAN=ON \
  -DLLAMA_BUILD_SERVER=ON \
  -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_UI=OFF
cmake --build /srv/lemonade/llama-cpp-ssd --target llama-server --parallel "$(nproc)"

# Required: make lemond discard any old process and launch the rebuilt binary.
sudo systemctl restart lemond
```

No files need to be copied after a rebuild: Lemonade launches the binary
directly from `/srv/lemonade/llama-cpp-ssd/bin`.

## Troubleshooting

### `Failed to execute: /srv/.../bin`

`llamacpp.vulkan_bin` was configured as a directory. Set it to the executable:

```bash
lemonade config set llamacpp.vulkan_bin=/srv/lemonade/llama-cpp-ssd/bin/llama-server
sudo systemctl restart lemond
```

### `llama-server failed to start`

Check that the staged executable resolves all libraries and that the service
can run it:

```bash
ldd /srv/lemonade/llama-cpp-ssd/bin/llama-server
sudo -u lemonade /srv/lemonade/llama-cpp-ssd/bin/llama-server --version
sudo journalctl -u lemond -n 200 --no-pager
```

### Lemonade reports `Permission denied` while scanning `/models`

Every model directory that Lemonade scans must be readable and traversable by
the `lemonade` user. Fix only the directory named in the log, for example:

```bash
sudo setfacl -m u:lemonade:rx /models/some-model/.private-directory
sudo systemctl restart lemond
```

For a model that is not discovered, ensure its parent directories are
traversable and the `.gguf` file is readable by `lemonade`.

### Cache is not being used

The cache is intentionally conservative. Entries are reused only when model,
context, KV layout, adapters, and prompt-prefix compatibility checks pass.
Inspect the server logs while making two equivalent long-prompt requests:

```bash
sudo journalctl -u lemond -f
```

Do not delete `/models/cache` while a model is loaded. To clear the cache,
unload models or stop Lemonade first, remove only the cache contents you mean
to discard, then restart `lemond`.

## Revert to Lemonade's bundled server

```bash
lemonade config set llamacpp.vulkan_bin=builtin
lemonade config set llamacpp.vulkan_args=''
sudo systemctl restart lemond
```

The SSD cache files in `/models/cache` remain until you explicitly remove them.
