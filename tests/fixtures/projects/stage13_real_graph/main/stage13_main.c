#include <stdio.h>

#include <stage13_header.h>
#include <stage13_package_only.h>

int stage13_generated_value(void);

int main(void) {
    int result = stage13_header_value() + stage13_package_only_value()
        + stage13_generated_value();
    printf("stage13-graph:%d\n", result);
    return result == 38 ? 0 : 1;
}
