/* Turns touchscreen input on an X display into plain left-mouse input.
 *
 * Wine selects XI2 touch events on its windows and turns them into Windows
 * pointer messages, which Bryce 3D (1998) ignores, so taps do nothing.
 * A passive touch grab on the root window outranks those selections: this
 * client receives every touch first, accepts it, and replays the first finger
 * through XTEST as button 1, which Bryce understands.
 *
 * Build: cc -O2 -o touch-bridge touch-bridge.c -lXi -lXtst -lX11
 */
#include <X11/Xlib.h>
#include <X11/extensions/XInput2.h>
#include <X11/extensions/XTest.h>
#include <math.h>
#include <stdio.h>

int main(void) {
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy) {
        fprintf(stderr, "touch-bridge: cannot open display\n");
        return 1;
    }
    int xi_opcode, ev, err, major = 2, minor = 2;
    if (!XQueryExtension(dpy, "XInputExtension", &xi_opcode, &ev, &err) ||
        XIQueryVersion(dpy, &major, &minor) != Success || major * 10 + minor < 22) {
        fprintf(stderr, "touch-bridge: XInput 2.2 is required\n");
        return 1;
    }
    if (!XTestQueryExtension(dpy, &ev, &err, &major, &minor)) {
        fprintf(stderr, "touch-bridge: XTEST is required\n");
        return 1;
    }

    Window root = DefaultRootWindow(dpy);
    unsigned char bits[XIMaskLen(XI_LASTEVENT)] = {0};
    XISetMask(bits, XI_TouchBegin);
    XISetMask(bits, XI_TouchUpdate);
    XISetMask(bits, XI_TouchEnd);
    XIEventMask mask = {XIAllMasterDevices, sizeof bits, bits};
    XIGrabModifiers mods = {XIAnyModifier, 0};
    if (XIGrabTouchBegin(dpy, XIAllMasterDevices, root, False, &mask, 1, &mods) != 0) {
        fprintf(stderr, "touch-bridge: touch grab refused\n");
        return 1;
    }
    XSync(dpy, False);
    fprintf(stderr, "touch-bridge: ready\n");

    int primary = -1; /* touch id driving the mouse, -1 when no finger is down */
    for (;;) {
        XEvent e;
        XNextEvent(dpy, &e);
        XGenericEventCookie *c = &e.xcookie;
        if (c->type != GenericEvent || c->extension != xi_opcode || !XGetEventData(dpy, c))
            continue;
        XIDeviceEvent *t = c->data;
        int x = (int)lround(t->root_x), y = (int)lround(t->root_y);
        switch (c->evtype) {
        case XI_TouchBegin:
            XIAllowTouchEvents(dpy, t->deviceid, t->detail, root, XIAcceptTouch);
            if (primary < 0) {
                primary = t->detail;
                XTestFakeMotionEvent(dpy, -1, x, y, CurrentTime);
                XTestFakeButtonEvent(dpy, 1, True, 10);
            }
            break;
        case XI_TouchUpdate:
            if (t->detail == primary)
                XTestFakeMotionEvent(dpy, -1, x, y, CurrentTime);
            break;
        case XI_TouchEnd:
            if (t->detail == primary) {
                XTestFakeMotionEvent(dpy, -1, x, y, CurrentTime);
                XTestFakeButtonEvent(dpy, 1, False, CurrentTime);
                primary = -1;
            }
            break;
        }
        XFlush(dpy);
        XFreeEventData(dpy, c);
    }
}
