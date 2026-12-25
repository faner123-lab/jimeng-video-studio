param(
    [string]$StudioDir = (Join-Path $env:USERPROFILE "jimeng-studio"),
    [string]$GeminiConfigDir = (Join-Path $env:USERPROFILE ".gemini\config"),
    [string]$PythonExe = "",
    [switch]$SkipWorkbench
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot

function Resolve-Python3 {
    param([string]$Hint)
    if ($Hint -and (Test-Path $Hint)) {
        return (Resolve-Path $Hint).Path
    }
    foreach ($cmd in @("python", "python3")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found) {
            try {
                $ver = & $found.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($LASTEXITCODE -eq 0 -and $ver -match '^3\.(\d+)$' -and ([int]$Matches[1] -ge 8)) {
                    return $found.Source
                }
            } catch { }
        }
    }
    $pyLauncher = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            $exe = & $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) {
                return $exe.Trim()
            }
        } catch { }
    }
    throw "未检测到 Python 3.8+，请先安装 Python 3.10+ 并加入 PATH（或通过 -PythonExe 指定路径）。"
}

$ResolvedPython = Resolve-Python3 -Hint $PythonExe
$StudioDir = [System.IO.Path]::GetFullPath($StudioDir)
$GeminiConfigDir = [System.IO.Path]::GetFullPath($GeminiConfigDir)
$PluginDest = Join-Path $GeminiConfigDir "plugins\jimeng-video-studio"
$ModeLabel = if ($SkipWorkbench) { "精简纯技能模式（不装工作台）" } else { "完整版（含即梦出片工作台）" }
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

Write-Host "=== 即梦半智能视频流水线 (v5.0) 安装程序 ===" -ForegroundColor Cyan
Write-Host "Mode        : $ModeLabel"
Write-Host "Python      : $ResolvedPython"
Write-Host "StudioDir   : $StudioDir"
Write-Host "PluginDest  : $PluginDest"
Write-Host ""

# 1. 创建并无损更新 Studio 运行目录（绝不覆盖用户项目、资产、声音、数据库与经验库）
New-Item -ItemType Directory -Force -Path $StudioDir | Out-Null
foreach ($sub in @("scripts", "workbench", "templates", "knowledge", "assets\characters", "assets\voices", "projects", "runtime")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $StudioDir $sub) | Out-Null
}

# 始终更新核心脚本、模板与知识库参考
Copy-Item -Recurse -Force (Join-Path $RepoRoot "studio\scripts\*") (Join-Path $StudioDir "scripts")
Copy-Item -Recurse -Force (Join-Path $RepoRoot "studio\templates\*") (Join-Path $StudioDir "templates")

$NoWbMarker = Join-Path $StudioDir ".no_workbench"
if ($SkipWorkbench) {
    # 精简纯技能模式：仅保留 run_dreamina_job.py 所需的 db.py（用于 submitId 幂等记录），清理工作台服务文件
    [System.IO.File]::WriteAllText($NoWbMarker, "skills-only mode`n", $Utf8NoBom)
    Copy-Item -Force (Join-Path $RepoRoot "studio\workbench\db.py") (Join-Path $StudioDir "workbench\db.py")
    foreach ($stale in @("workbench\server.py", "workbench\start_workbench.ps1", "workbench\start_workbench.sh", "workbench\web", "workbench\mcp_app", "启动即梦工作台.bat")) {
        $stalePath = Join-Path $StudioDir $stale
        if (Test-Path $stalePath) {
            Remove-Item -Recurse -Force $stalePath
        }
    }
} else {
    # 完整模式：安装全部工作台后端、原生 MCP App UI 与浏览器伴侣版
    if (Test-Path $NoWbMarker) {
        Remove-Item -Force $NoWbMarker
    }
    Copy-Item -Recurse -Force (Join-Path $RepoRoot "studio\workbench\*") (Join-Path $StudioDir "workbench")
    Copy-Item -Force (Join-Path $RepoRoot "studio\启动即梦工作台.bat") (Join-Path $StudioDir "启动即梦工作台.bat")
}

# 更新通用方法论参考库（不覆盖用户持续沉淀的 lessons-learned.md）
foreach ($doc in @("metaphor-library.md", "transition-prompts.md", "copywriting-playbook.md", "style-playbooks.md")) {
    $src = Join-Path $RepoRoot "studio\knowledge\$doc"
    if (Test-Path $src) {
        Copy-Item -Force $src (Join-Path $StudioDir "knowledge\$doc")
    }
}

# 仅在首次安装时写入初始化模板文件（已存在则绝不覆盖）
$StarterFiles = @(
    "knowledge\lessons-learned.md",
    "assets\characters\CHARACTER_INDEX.md",
    "assets\voices\README.md",
    "projects\README.md"
)
foreach ($rel in $StarterFiles) {
    $src = Join-Path $RepoRoot "studio\$rel"
    $dst = Join-Path $StudioDir $rel
    if ((Test-Path $src) -and (-not (Test-Path $dst))) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
        Copy-Item $src $dst
    }
}
Write-Host "[1/3] 已更新运行目录：$StudioDir（已保护既有项目/资产/经验库/数据库）" -ForegroundColor Green

# 2. 安装 Antigravity 原生插件（绝不修改 config.json）
New-Item -ItemType Directory -Force -Path $PluginDest | Out-Null
foreach ($sub in @("assets", "rules", "skills")) {
    $dstSub = Join-Path $PluginDest $sub
    if (Test-Path $dstSub) {
        Remove-Item -Recurse -Force $dstSub
    }
}
Copy-Item -Recurse -Force (Join-Path $RepoRoot "plugin\assets") (Join-Path $PluginDest "assets")
Copy-Item -Recurse -Force (Join-Path $RepoRoot "plugin\rules") (Join-Path $PluginDest "rules")

$StudioFwd = $StudioDir.Replace('\', '/').TrimEnd('/')
$McpOutPath = Join-Path $PluginDest "mcp_config.json"

if ($SkipWorkbench) {
    # 精简纯技能模式：不装 mcp_config.json 和 jimeng-workbench-ops
    if (Test-Path $McpOutPath) {
        Remove-Item -Force $McpOutPath
    }
    $SkillsDest = Join-Path $PluginDest "skills"
    New-Item -ItemType Directory -Force -Path $SkillsDest | Out-Null
    foreach ($sk in @("viral-script-rewriter", "pixrelay-img", "jimeng-video-director")) {
        Copy-Item -Recurse -Force (Join-Path $RepoRoot "plugin\skills\$sk") (Join-Path $SkillsDest $sk)
    }

    # 写入精简版 plugin.json（仅保留官方允许字段）
    $BaseManifest = Get-Content (Join-Path $RepoRoot "plugin\plugin.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $LiteManifest = [ordered]@{
        name             = $BaseManifest.name
        displayName      = "即梦爆款视频流水线（纯技能版）"
        description      = "Antigravity 单窗口全链路爆款视频生产插件（精简纯技能模式，未装可视化工作台）：内置文案控度改写、PixRelay 静默生图、即梦 v4.1 总导演与本地精剪技能及三阶段自动路由规则。"
        logo             = $BaseManifest.logo
        suggestedPrompts = @(
            "帮我把这条参考爆款文案改写成原创高转化脚本",
            "用 PixRelay 帮我设计原创 IP 正脸和全身定妆图",
            "用即梦总导演技能从 0 到 1 带我做一条爆款视频"
        )
        version          = $BaseManifest.version
        repository       = $BaseManifest.repository
    }
    [System.IO.File]::WriteAllText((Join-Path $PluginDest "plugin.json"), ($LiteManifest | ConvertTo-Json -Depth 5), $Utf8NoBom)

    # 在规则末尾追加当前安装模式说明
    $ModeNote = "`n---`n`n> **当前安装模式**：精简纯技能版（未安装「即梦出片工作台」MCP App）。``run_dreamina_job.py`` 会自动跳过工作台并直接在回复中输出可点击即梦画布链接；以后若想开启工作台，随时不带 ``-SkipWorkbench`` 重跑安装脚本即可。`n"
    $RulesFile = Join-Path $PluginDest "rules\AGENTS.md"
    $RulesTxt = [System.IO.File]::ReadAllText($RulesFile, [System.Text.Encoding]::UTF8)
    [System.IO.File]::WriteAllText($RulesFile, ($RulesTxt + $ModeNote), $Utf8NoBom)
} else {
    # 完整模式：安装全部技能 + 渲染 mcp_config.json
    Copy-Item -Force (Join-Path $RepoRoot "plugin\plugin.json") (Join-Path $PluginDest "plugin.json")
    Copy-Item -Recurse -Force (Join-Path $RepoRoot "plugin\skills") (Join-Path $PluginDest "skills")

    $PythonFwd = $ResolvedPython.Replace('\', '/')
    $PyJsonVal = $PythonFwd | ConvertTo-Json -Compress
    $StudioJsonVal = $StudioFwd | ConvertTo-Json -Compress
    $PyEscaped = $PyJsonVal.Substring(1, $PyJsonVal.Length - 2)
    $StudioEscaped = $StudioJsonVal.Substring(1, $StudioJsonVal.Length - 2)

    $TplPath = Join-Path $RepoRoot "plugin\mcp_config.template.json"
    $McpContent = [System.IO.File]::ReadAllText($TplPath, [System.Text.Encoding]::UTF8)
    $McpContent = $McpContent.Replace("{{PYTHON_EXE}}", $PyEscaped).Replace("{{STUDIO_ROOT}}", $StudioEscaped)
    [System.IO.File]::WriteAllText($McpOutPath, $McpContent, $Utf8NoBom)
}

# 将插件内规则与技能中的 ~/jimeng-studio 替换为本次实际安装的 StudioDir
$FilesToRewrite = @()
$FilesToRewrite += Get-ChildItem (Join-Path $PluginDest "rules") -Filter "*.md" -Recurse -File -ErrorAction SilentlyContinue
$FilesToRewrite += Get-ChildItem (Join-Path $PluginDest "skills\jimeng-video-director") -Filter "*.md" -Recurse -File -ErrorAction SilentlyContinue
$FilesToRewrite += Get-ChildItem (Join-Path $PluginDest "skills\pixrelay-img") -Filter "*.md" -Recurse -File -ErrorAction SilentlyContinue
foreach ($f in $FilesToRewrite) {
    $txt = [System.IO.File]::ReadAllText($f.FullName, [System.Text.Encoding]::UTF8)
    if ($txt.Contains("~/jimeng-studio")) {
        $newTxt = $txt.Replace("~/jimeng-studio", $StudioFwd)
        [System.IO.File]::WriteAllText($f.FullName, $newTxt, $Utf8NoBom)
    }
}
Write-Host "[2/3] 已安装 Antigravity 插件（$ModeLabel）：$PluginDest" -ForegroundColor Green

# 3. 执行只读环境自检（不因缺少可选外部 CLI 而中断安装）
Write-Host "[3/3] 正在运行环境自检（只读 · 零密钥读取）..." -ForegroundColor Cyan
$env:JIMENG_STUDIO_ROOT = $StudioDir
$env:JIMENG_GEMINI_CONFIG_DIR = $GeminiConfigDir
try {
    & $ResolvedPython (Join-Path $StudioDir "scripts\check_env.py")
} catch {
    Write-Warning "环境自检执行提示：$($_.Exception.Message)"
}

Write-Host ""
Write-Host "安装完成！（$ModeLabel）" -ForegroundColor Green
if ($SkipWorkbench) {
    Write-Host "- 无需重启 Antigravity，全套技能与三阶段自动路由规则立即生效！"
    Write-Host "- 以后如果想要「即梦出片工作台」，随时不带 -SkipWorkbench 重跑本脚本即可开启（不会覆盖你的项目、IP、干声和数据库）。"
} else {
    Write-Host "- 请刷新或重启一次 Antigravity，左侧栏与右侧栏 + 菜单即会出现「即梦出片工作台」。"
    Write-Host "- 浏览器伴侣版可随时双击：$StudioDir\启动即梦工作台.bat"
    Write-Host "- 以后更新只需在仓库目录执行 git pull，再重跑本脚本即可（不会覆盖你的项目、IP、干声和数据库）。"
}
