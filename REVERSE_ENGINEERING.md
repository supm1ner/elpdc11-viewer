# Реверс-инжиниринг Epson ELPDC11 (драйверы и ПО) и наш Python-просмотрщик

## 1. Что скачано с сайта Epson

Страница поддержки:
`https://epson.com/Support/Projectors/Document-Cameras/Epson-ELPDC11-Document-Camera/s/SPT_V12H377020`

Для скачивания нужен браузерный User-Agent и параметр `?review-filter=<OS>`
(без User-Agent Incapsula отдаёт «Request unsuccessful»).

| Файл | URL | Размер | SHA-256 |
|---|---|---:|---|
| `TWAIN_DC_2.0.5.exe` | `https://ftp.epson.com/drivers/TWAIN_DC_2.0.5.exe` | 3 982 960 | `9a2f7dc06605a4d0846c29cf85e565bd36cfbfae87a3590eadf0741110b0236e` |
| `epson17468.exe` | `https://ftp.epson.com/drivers/epson17468.exe` | 16 852 920 | `a14785feff97c69b0641a18c20e4c63c1e6763a42addc8ae556a7d3e16be12df` |
| `elpdc11ug.pdf` (руководство ELPDC11) | с сайта Epson Support | — | `df1d64b704cb561dd8c33041533446c45b65e0de23355aa3c3a980d61cd779dd` |

Также на странице есть `EITV522Win_WEB.exe` (Easy Interactive Tools, не камера-специфичный) и
macOS-образы `EIT_4.2.3.dmg`, `EIT_5.12.dmg`, `EITV522_MacOSX.dmg` — для задачи просмотра
камеры на Linux/Windows они не нужны.

## 2. Распаковка

### 2.1 `TWAIN_DC_2.0.5.exe` (TWAIN-драйвер)
* Инсталлятор Inno Setup 5.5.7. Распакован `innoextract` 1.9.
* Внутри лежит `code$MyTemp/cm$MDL/setup.exe` (9 071 704 байт) — InstallShield 12
  single-file package.
* В overlay найдены записи `Disk1\data1.cab`, `Disk1\data1.hdr`, `Disk1\data2.cab`
  (сжатые потоки InstallShield). Они вырезаны по встроенным заголовкам `ISc(` и их
  размерам (3967094 / 29152 / 763333 байт), после чего распакованы самосборным
  `unshield` из исходников `https://github.com/twogood/unshield`.
* Получены (x86 и x64):
  * `twaindrv_x86/edctwn.ds` (746 496 байт) — TWAIN-драйвер (DS_Entry);
  * `twaindrv_x64/edctwn.ds` (889 856 байт);
  * `servicemod_x86/edcbmm.exe` (101 888 байт) и `servicemod_x64/edcbmm.exe` (123 904 байт) —
    COM/сервисный модуль `EDCBMM`.

### 2.2 `epson17468.exe` (Button Manager / ПО камеры)
* WinZip Self-Extractor, внутри ZIP: `data1.cab`, `data1.hdr`, `data2.cab`, `setup.exe`, `setup.ini`,
  `setup.inx`, `engine32.cab`, `Twain Driver for Epson Document Camera/Setup.exe`.
* `data1.cab` распакован `unshield`; полезные файлы:
  * `ELPDCBM.exe` (225 280 байт) — Button Manager for EPSON Document Camera v1.2;
  * `emxunit.dll` (493 056 байт) — Empia UVC Extension Unit COM-библиотека;
  * `Install_UvcCtrl.exe` (24 576 байт) — установщик/регистратор UVC-контрола.

## 3. Дизассемблирование и ключевые находки

Дизассемблирование выполнено `objdump -d -M intel` (x86).
Артефакты лежат в `re/disassembly/`, строки — в `re/strings/`, извлечённые PE-файлы —
в `re/extracted/`.

### 3.1 `edctwn.ds` — TWAIN-драйвер (версия 2.00.0004)

Импорты: `KERNEL32`, `USER32`, `GDI32`, `WINSPOOL.DRV`, `ADVAPI32`, `SHELL32`,
`SHLWAPI`, `ole32`, `OLEAUT32`, `PSAPI.DLL`. **Ни HID, ни проприетарного kernel-драйвера.**
Внутри — DirectShow (COM GUID лежат в `.rdata` возле `0x100675d0`):

* `CLSID_SystemDeviceEnum` `{62BE5D10-60EB-11D0-BD3B-00A0C911CE86}`
* `CLSID_VideoInputDeviceCategory` `{860BB310-5D01-11D0-BD3B-00A0C911CE86}`
* `IID_ICreateDevEnum` `{29840822-5B84-11D0-BD3B-00A0C911CE86}`
* `CLSID_FilterGraph` `{E436EBB3-524F-11CE-9F53-0020AF0BA770}`
* `CLSID_SampleGrabber` `{C1F400A0-3F08-11D3-9F0B-006008039E37}`,
  `IID_ISampleGrabber` `{6B652FFF-11FE-4FCE-92AD-0266B5D7C78F}`
* `IID_IAMStreamConfig` `{C6E13340-30AC-11D0-A18C-00A0C9118956}`
* `IID_IAMVideoProcAmp` `{C6E13360-30AC-11D0-A18C-00A0C9118956}`,
  `IID_IAMCameraControl` `{C6E13370-30AC-11D0-A18C-00A0C9118956}`,
  `IID_IKsControl` `{28F54685-06FD-11D2-B27A-00A0C9223196}`
* `GUID_NodeInterfaces` `{5A215226-3289-4156-894A-5C557CDF9664}`

Строки (UTF-16LE в `.rdata`, VA `0x1008b900+`):
`EPSON ELPDC11`, `DevicePath`, `FriendlyName`, `vid_04b8`, `vid_04b8&pid_0f01`,
`Sample Grabber`, `Device Filter`, `Video Renderer`, `YUY2`, `MJPEG`,
`ELPDC06`, `ELPDC07`, `ELPDCBM.EXE`, `EDCBMM.EDCBMMAccess.1`.

Логика (подтверждена перекрёстными ссылками в дизассемблере):
1. Перечисляет устройства категории DirectShow `Video Input Device`.
2. Читает свойства `DevicePath` и `FriendlyName`.
3. Отбирает камеру по `DevicePath`, содержащему `vid_04b8&pid_0f01` (Epson ELPDC11,
   USB VID `04b8`, PID `0f01`), и имени `EPSON ELPDC11`.
4. Строит граф `Device Filter -> Sample Grabber` (захват кадров через callback),
   настраивает формат через `IAMStreamConfig`, поддерживает `MEDIASUBTYPE_YUY2`
   (FourCC `YUY2`) и `MEDIASUBTYPE_MJPG` (FourCC `MJPG`).
5. Резолюции/форматы перечисляются из возможностей DirectShow-устройства
   (классы `CUVCMediaFormat`, `CUVCDeviceInfo`, `CEDCICapXResolution`,
   `CEDCICapYResolution`, строка формата «` x `»). В руководстве ELPDC11:
   USB-разрешения QVGA 320x240, VGA 640x480, SVGA 800x600, XGA 1024x768,
   SXGA 1280x1024, UXGA 1600x1200, до 30 fps.

**Вывод:** в режиме `USB Mode = Application` ELPDC11 — обычная **UVC-камера**.
Проприетарного видеопротокола нет: Windows использует стандартный UVC/DirectShow
(плюс Sample Grabber в TWAIN-драйвере). На Linux это штатный `uvcvideo` + V4L2,
поэтому наш скрипт может обращаться к камере напрямую через V4L2.

### 3.2 Button Manager (`ELPDCBM.exe`, `emxunit.dll`, `edcbmm.exe`)

Это управление кнопками/зумом камеры, **на видеопоток не влияет**.

`ELPDCBM.exe`:
* импортирует `HID.DLL` (`HidD_GetFeature`, `HidD_SetFeature`) и `SETUPAPI.dll`
  (`SetupDiEnumDeviceInterfaces`, `SetupDiGetDeviceInterfaceDetailA`);
* строки: `Vid_04b8&Pid_0c05`, `Vid_04b8&Pid_0c02`, `Vid_04b8&Pid_0f01`
  (старые модели и ELPDC11);
* `Software\ArcSoft\ArcSoft Application software for EPSON Document Camera\3.0\`
  и вариант для `ELPDC06`, значения `Capture/ZoomIn`, `Capture/ZoomOut`, `Capture/Record`;
* `Software\Empia\UVC Extension Control`, `Empia VideoClass HidClass Library`,
  `emxunit.dll`, `\Install_UvcCtrl.exe`, `DllRegisterServer`;
* `ZOOM+`, `ZOOM-`, `Button information`, `Recording Video` (ресурсы/строки UI).

`emxunit.dll` (Delphi/ATL COM):
* экспортирует `DllCanUnloadNow`, `DllGetClassObject`, `DllRegisterServer`,
  `DllUnregisterServer`, а также `@Emxunit_tlb@CLSID_ExtensionUnit`,
  `@Emxunit_tlb@IID_IExtensionUnit`, `@Emxunit_tlb@IID_IKsNodeControl`;
* встроенная type library: CoClass `ExtensionUnit`, интерфейсы `IKsNodeControl`,
  `IExtensionUnit`; методы `put_NodeId`, `put_KsControl`, `get_InfoSize`, `get_Info`,
  `get_PropertySize`, `get_Property`, `put_Property`, свойство `Ready`;
* работает с UVC extension unit через `IKsControl`.

`edcbmm.exe` (`EDCBMM`, версия 2.0.3.0):
* COM-сервер, AppID `{545D53AD-737A-4A2F-8133-7458E2E4FCDC}`,
  описание `USB Extension Unit Interface Handler`;
* реестр: `SYSTEM\CurrentControlSet\Control\NodeInterfaces\{5A215226-3289-4156-894A-5C557CDF9664}`.

## 4. Наш просмотрщик `elpdc11_viewer.py`

Скрипт находится в `/home/supminer/fizik/elpdc11_viewer.py`.
Он повторяет логику драйвера, но на Linux/V4L2:

* перечисляет `/dev/video*`, приоритетно выбирает устройство с USB `04b8:0f01`
  (через sysfs `idVendor`/`idProduct`), предупреждает, если выбрана другая камера;
* через ioctl V4L2 (`ctypes`) перечисляет форматы и кадровые интервалы, выбирает
  `MJPG` (MJPEG) или `YUYV` (YUY2, аналог `MEDIASUBTYPE_YUY2`), ставит разрешение
  (по умолчанию максимум до UXGA 1600x1200 из руководства) и fps (по умолчанию до 30);
* захват через `mmap`-буферы V4L2 (`REQBUFS`/`QUERYBUF`/`QBUF`/`DQBUF`, 4 буфера);
* декодирование:
  * MJPEG/JPEG — `GdkPixbuf.PixbufLoader` (libjpeg);
  * YUYV/UYVY — `libswscale` из FFmpeg через `ctypes` (быстро), с медленным
    Pure-Python fallback;
* показ в GTK3-окне (Cairo + Pango), масштабирование с сохранением пропорций;
* горячие клавиши: `1..6` — QVGA/VGA/SVGA/XGA/SXGA/UXGA, `M` — MJPEG/YUY2,
  `S` — снимок (MJPEG сохраняется как исходный JPEG, остальное как PNG),
  `F` — полный экран, `R` — переоткрыть устройство, `Q`/`Esc` — выход;
* `--list` — вывод устройств, форматов, разрешений и fps без GUI;
* `--test-pattern` — синтетическая картинка для проверки GUI без камеры.

Примеры:
```bash
./elpdc11_viewer.py                  # автоопределение ELPDC11, MJPEG до 1600x1200
./elpdc11_viewer.py --list           # посмотреть, что отдаёт камера
./elpdc11_viewer.py --resolution 1280x1024 --format mjpg
./elpdc11_viewer.py --format yuyv --resolution 640x480
./elpdc11_viewer.py --device /dev/video0
./elpdc11_viewer.py --test-pattern
```

Перед запуском на камере должно быть выбрано:
`Menu -> Function -> USB Mode -> Application` (не Mass Storage).

## 5. Проверка

В этой среде камера не подключена (`/dev/video*` отсутствует), поэтому проверено:
* синтаксис/CLI, `--list` (корректное сообщение при отсутствии камеры);
* декодирование синтетических кадров MJPEG (через GdkPixbuf) и YUYV/UYVY
  (через libswscale и Pure-Python fallback);
* запуск GTK-интерфейса в режиме `--test-pattern` (окно работает без ошибок).

С реальным ELPDC11 остаётся проверить на машине с камерой: `--list` должен показать
`/dev/videoN [04b8:0f01] Epson ELPDC11` и форматы MJPG/YUYV.
