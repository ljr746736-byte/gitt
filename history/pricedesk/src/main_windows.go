package main

import (
	"context"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	webview "github.com/jchv/go-webview2"
	"github.com/jchv/go-webview2/webviewloader"
	"golang.org/x/sys/windows"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

//go:embed ui/*
var assets embed.FS

func asset(name string) string {
	data, e := assets.ReadFile("ui/" + name)
	if e != nil {
		panic(e)
	}
	return string(data)
}
func page() string {
	html := strings.Replace(asset("index.html"), `<link rel="stylesheet" href="style.css">`, "<style>"+asset("style.css")+"</style>", 1)
	for _, name := range []string{"pricing.js", "app.js"} {
		html = strings.Replace(html, `<script src="`+name+`"></script>`, "<script>"+asset(name)+"</script>", 1)
	}
	return html
}
func alert(msg string) {
	text, _ := syscall.UTF16PtrFromString(msg)
	title, _ := syscall.UTF16PtrFromString("尺价")
	syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(text)), uintptr(unsafe.Pointer(title)), 0x40)
}
func main() {
	runtime.LockOSThread()
	mutexName := windows.StringToUTF16Ptr(`Local\ChiJiaPriceDesk_T032`)
	raw, _, createErr := syscall.NewLazyDLL("kernel32.dll").NewProc("CreateMutexW").Call(0, 0, uintptr(unsafe.Pointer(mutexName)))
	handle := windows.Handle(raw)
	if handle != 0 && createErr == windows.ERROR_ALREADY_EXISTS {
		if handle != 0 {
			windows.CloseHandle(handle)
		}
		alert("尺价已经打开，请切换到已有窗口。")
		return
	}
	if handle == 0 {
		alert("无法启动桌面窗口。")
		return
	}
	defer windows.CloseHandle(handle)
	if v, e := webviewloader.GetInstalledVersion(); e != nil || v == "" {
		alert("请先安装 Microsoft Edge WebView2 Evergreen Runtime，再打开尺价。")
		return
	}
	dir, err := os.UserConfigDir()
	if err != nil {
		alert("无法读取本机应用目录。")
		return
	}
	dir = filepath.Join(dir, "ChiJiaPriceDesk")
	if err = os.MkdirAll(dir, 0700); err != nil {
		alert("无法创建商品存档目录。")
		return
	}
	s := service{dir: dir, provider: "local", model: localModel, key: strings.TrimSpace(os.Getenv("OPENAI_API_KEY"))}
	if s.key != "" {
		s.provider = "openai"
		s.model = defaultModel
	}
	w := webview.NewWithOptions(webview.WebViewOptions{DataPath: filepath.Join(dir, "WebView2"), AutoFocus: true, WindowOptions: webview.WindowOptions{Title: "尺价 · 新品定价与销售复盘", Width: 1100, Height: 780, IconId: 2, Center: true}})
	if w == nil {
		alert("无法打开 WebView2 窗口。")
		return
	}
	defer w.Destroy()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	pending := false
	advice := func(id int, report string) error {
		if pending {
			return errors.New("上一条请求仍在处理，请稍后再试。")
		}
		if len(report) > 20000 || !json.Valid([]byte(report)) {
			return errors.New("测算数据无效。")
		}
		provider, model, key := s.provider, s.model, s.key
		if provider == "openai" && key == "" {
			return errors.New("请先配置 OpenAI API Key。")
		}
		pending = true
		go func() {
			client := apiClient()
			var result string
			var apiErr error
			if provider == "local" {
				client.Timeout = 100 * time.Second
				result, apiErr = localExplain(ctx, client, localEndpoint, model, report)
			} else {
				result, apiErr = explain(ctx, client, endpoint, key, model, report)
			}
			if ctx.Err() != nil {
				return
			}
			if apiErr != nil {
				result = apiErr.Error()
			}
			encoded, _ := json.Marshal(result)
			w.Dispatch(func() {
				pending = false
				w.Eval(fmt.Sprintf("window.receiveAdvice(%d,%t,%s)", id, apiErr == nil, encoded))
			})
		}()
		return nil
	}
	for name, fn := range map[string]any{"loadWorkspace": s.load, "saveProduct": s.save, "configureAI": s.configure, "startAdvice": advice} {
		if err = w.Bind(name, fn); err != nil {
			alert("桌面功能初始化失败。")
			return
		}
	}
	w.SetHtml(page())
	w.Run()
}
