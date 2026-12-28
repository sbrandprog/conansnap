#include <stdio.h>

int main(int argc, char **argv) {
    FILE *output;
    int failed;
    if (argc != 2) {
        return 2;
    }
    output = fopen(argv[1], "w");
    if (output == NULL) {
        return 3;
    }
    failed = fprintf(output, "int stage13_generated_value(void) { return 7; }\n") < 0;
    if (fclose(output) != 0) {
        return 4;
    }
    return failed ? 5 : 0;
}
