$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install -r requirements.txt 'pyinstaller>=6,<7'
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed' }
python -m PyInstaller --clean --noconfirm --onefile --console --collect-all selenium --hidden-import selenium.webdriver.edge.webdriver --hidden-import selenium.webdriver.edge.service --distpath src-tauri/collector-bin --name pdd-collector src-tauri/collector/pdd_collector.py
if ($LASTEXITCODE -ne 0) { throw 'Collector build failed' }
$worker = (Resolve-Path 'src-tauri/collector-bin/pdd-collector.exe').Path
$handshake = '{"action":"shutdown"}' | & $worker
if ($LASTEXITCODE -ne 0 -or (($handshake | ConvertFrom-Json).event -ne 'ready')) { throw 'Collector handshake failed' }
& $worker --smoke-test-edge
if ($LASTEXITCODE -ne 0) { throw 'Packaged collector failed to start and read a page in Edge' }
npm ci
if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' }
npm run tauri:build -- --bundles nsis
if ($LASTEXITCODE -ne 0) { throw 'Tauri build failed' }
Get-ChildItem 'src-tauri/target/release/bundle/nsis/*.exe' -ErrorAction Stop
