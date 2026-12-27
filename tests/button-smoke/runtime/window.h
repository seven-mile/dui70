#pragma once

// One UI thread, one window. The callback runs synchronously and must not
// destroy the window or throw. All resource IDs and text are UTF-16.
class ButtonWindow final {
public:
    ButtonWindow();
    ~ButtonWindow();
    ButtonWindow(const ButtonWindow&) = delete;
    ButtonWindow& operator=(const ButtonWindow&) = delete;

    bool open(const char16_t* xml, const char16_t* root, const char16_t* button,
              void (*clicked)(), bool activate);
    bool invoke();
    bool pump(unsigned milliseconds);
    bool close();

private:
    struct State;
    State* state;
};
