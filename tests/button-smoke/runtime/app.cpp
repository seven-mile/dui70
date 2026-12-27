#include "window.h"
#include <cstdio>
#include <cstring>

static int clicks;

int main(int argc, char** argv) {
    setvbuf(stdout, nullptr, _IONBF, 0);
    const bool automatic = argc == 2 && !std::strcmp(argv[1], "--auto");
    const auto xml = uR"xml(<duixml>
      <Element resid="Main" sheet="state" layout="borderlayout()" background="white">
        <Button id="atom(Test)" layoutpos="absolute" x="20" y="20"
                width="200" height="52" active="mouse" content="Click me" contentalign="middlecenter" />
      </Element>
      <stylesheets><style resid="state">
        <Button background="rgb(192,220,244)" />
        <if mousefocused="true"><Button background="rgb(152,202,242)" /></if>
        <if pressed="true"><Button background="rgb(104,174,226)" /></if>
      </style></stylesheets>
    </duixml>)xml";

    ButtonWindow window;
    if (!window.open(xml, u"Main", u"Test", [] {
            std::printf("Button::Click %d\n", ++clicks);
        }, !automatic)) return 2;

    if (!window.pump(150)) return 3;
    if (automatic && !window.invoke()) return 4;
    if (!automatic) std::puts("Click the button once within 60 seconds.");
    for (int i = 0; !clicks && i < (automatic ? 150 : 3000); ++i)
        if (!window.pump(20)) break;

    bool ok = window.pump(50) && clicks == 1;
    ok = window.close() && ok;
    std::puts(ok ? "PASS" : "FAIL");
    return ok ? 0 : 1;
}
