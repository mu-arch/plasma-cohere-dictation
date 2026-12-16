#pragma once
#include <linux/uinput.h>
#include <fcntl.h>
#include <unistd.h>
#include <cstdio>
#include <cstring>
#include <stdexcept>
class Keyboard {
    int fd = -1;

  public:
    Keyboard() {
        fd = open("/dev/uinput", O_WRONLY | O_CLOEXEC | O_NONBLOCK);
        if (fd < 0 || ioctl(fd, UI_SET_EVBIT, EV_KEY) < 0)
            throw std::runtime_error("Cannot open virtual keyboard");
        for (int k = KEY_1; k <= KEY_SLASH; k++)
            if (k != KEY_ENTER && k != KEY_LEFTCTRL && k != KEY_TAB && k != KEY_BACKSPACE)
                ioctl(fd, UI_SET_KEYBIT, k);
        ioctl(fd, UI_SET_KEYBIT, KEY_SPACE);
        uinput_setup setup{};
        setup.id.bustype = BUS_VIRTUAL;
        setup.id.vendor = 0xfeed;
        setup.id.product = 0xd101;
        snprintf(setup.name, sizeof(setup.name), "Cohere Dictation Text");
        if (ioctl(fd, UI_DEV_SETUP, &setup) < 0 || ioctl(fd, UI_DEV_CREATE) < 0)
            throw std::runtime_error("Cannot create virtual keyboard");
    }
    ~Keyboard() {
        if (fd >= 0) {
            ioctl(fd, UI_DEV_DESTROY);
            close(fd);
        }
    }

  private:
    bool key(int code, int value) {
        input_event ev[2]{};
        ev[0].type = EV_KEY;
        ev[0].code = code;
        ev[0].value = value;
        ev[1].type = EV_SYN;
        ev[1].code = SYN_REPORT;
        return write(fd, ev, sizeof(ev)) == ssize_t(sizeof(ev));
    }

  public:
    bool type(char c, bool caps) {
        // Printable US keys only. Never emit Enter, Tab, Ctrl or Alt.
        constexpr const char *plain = R"keys(1234567890-=qwertyuiop[]asdfghjkl;'`\zxcvbnm,./ )keys";
        constexpr const char *shift = R"keys(!@#$%^&*()_+QWERTYUIOP{}ASDFGHJKL:"~|ZXCVBNM<>? )keys";
        const int codes[] = {2,  3,  4,  5,  6,  7,  8,  9,  10, 11, 12, 13, 16, 17, 18, 19,
                             20, 21, 22, 23, 24, 25, 26, 27, 30, 31, 32, 33, 34, 35, 36, 37,
                             38, 39, 40, 41, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 57};
        const char *at = strchr(plain, c);
        bool up = !at;
        if (up)
            at = strchr(shift, c);
        if (!at || !c)
            return false;
        int k = codes[at - (up ? shift : plain)];
        if (caps && ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z')))
            up = !up;
        if (up && !key(KEY_LEFTSHIFT, 1))
            return false;
        bool ok = key(k, 1) && key(k, 0);
        if (up)
            ok = key(KEY_LEFTSHIFT, 0) && ok;
        return ok;
    }
};
