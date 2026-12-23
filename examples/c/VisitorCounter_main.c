/* Generated Plainstep trace runner. Enter unsigned decimal values, one step per line.
   Input order: visitor_is_entering visitor_is_leaving */
#include "VisitorCounter.h"
#include <stdio.h>
#include <inttypes.h>
#include <string.h>

static bool number(const char *token, uint64_t *result) {
    if (!token || !*token) return false;
    uint64_t value = 0;
    for (; *token; ++token) {
        if (*token < '0' || *token > '9') return false;
        unsigned digit = (unsigned)(*token - '0');
        if (value > (UINT64_MAX - digit) / 10) return false;
        value = value * 10 + digit;
    }
    *result = value;
    return true;
}

int main(void) {
    ps_VisitorCounter_State state = ps_VisitorCounter_initial();
    char line[4096];
    size_t row = 0;
    while (fgets(line, sizeof line, stdin)) {
        ++row;
        if (!strchr(line, '\n') && !feof(stdin)) goto invalid;
        ps_VisitorCounter_Inputs inputs = {0};
        ps_VisitorCounter_Outputs outputs;
        ps_VisitorCounter_State next;
        const char *sep = " \t\r\n";
        uint64_t flag;
        if (!number(strtok(line, sep), &flag) || flag > 1) goto invalid;
        inputs.i_visitor_is_entering = flag != 0;
        if (!number(strtok(NULL, sep), &flag) || flag > 1) goto invalid;
        inputs.i_visitor_is_leaving = flag != 0;
        if (strtok(NULL, sep)) goto invalid;
        if (!ps_VisitorCounter_step(state, inputs, &outputs, &next)) goto invalid;
        fputs("{", stdout);
        fputs("\"inputs\":", stdout);
        fputs("{", stdout);
        fputs("\"visitor_is_entering\":", stdout);
        fputs(inputs.i_visitor_is_entering ? "true" : "false", stdout);
        fputs(",\"visitor_is_leaving\":", stdout);
        fputs(inputs.i_visitor_is_leaving ? "true" : "false", stdout);
        fputs("}", stdout);
        fputs(",", stdout);
        fputs("\"outputs\":", stdout);
        fputs("{", stdout);
        fputs("\"space_is_available\":", stdout);
        fputs(outputs.o_space_is_available ? "true" : "false", stdout);
        fputs(",\"displayed_count\":", stdout);
        printf("%" PRIu64, outputs.o_displayed_count);
        fputs("}", stdout);
        fputs(",\"next\":", stdout);
        fputs("{", stdout);
        fputs("\"number_of_visitors\":", stdout);
        printf("%" PRIu64, next.s_number_of_visitors);
        fputs("}", stdout);
        puts("}");
        state = next;
    }
    return ferror(stdin) || fflush(stdout) != 0;
invalid:
    fprintf(stderr, "Rejected line %zu. Expected legal input values in order: visitor_is_entering visitor_is_leaving\n", row);
    return 2;
}
