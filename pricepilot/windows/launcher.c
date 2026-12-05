#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>
#include <stdio.h>
/* Start the bundled interpreter inside this GUI process. No external Python or PATH lookup. */
int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmd, int show) {
    wchar_t root[MAX_PATH], runtime[MAX_PATH], library[MAX_PATH], python[MAX_PATH], entry[MAX_PATH];
    DWORD size = GetModuleFileNameW(NULL, root, MAX_PATH);
    if (!size || size >= MAX_PATH) goto failed;
    wchar_t *last = wcsrchr(root, L'\\');
    if (!last) goto failed;
    *last = 0;
    if (swprintf(runtime, MAX_PATH, L"%ls\\runtime", root)<0 ||
        swprintf(library, MAX_PATH, L"%ls\\python314.dll", runtime)<0 ||
        swprintf(python, MAX_PATH, L"%ls\\pythonw.exe", runtime)<0 ||
        swprintf(entry, MAX_PATH, L"%ls\\app\\main.pyw", root)<0) goto failed;
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!AddDllDirectory(runtime)) goto failed;
    HMODULE lib = LoadLibraryExW(library, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!lib) goto failed;
    typedef int (__cdecl *main_fn)(int, wchar_t **);
    main_fn py_main = (main_fn)GetProcAddress(lib, "Py_Main");
    if (!py_main) goto failed;
    wchar_t *arguments[] = { python, entry, NULL };
    return py_main(2, arguments);
failed:
    MessageBoxW(NULL, L"Could not open the bundled runtime. Please reinstall PricePilot.", L"PricePilot", MB_ICONERROR);
    return 1;
}
