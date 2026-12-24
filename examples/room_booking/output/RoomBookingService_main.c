/* Generated Plainstep trace runner. Enter unsigned decimal values, one step per line.
   Input order: action guest_number */
#include "RoomBookingService.h"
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
    ps_RoomBookingService_State state = ps_RoomBookingService_initial();
    char line[4096];
    size_t row = 0;
    while (fgets(line, sizeof line, stdin)) {
        ++row;
        if (!strchr(line, '\n') && !feof(stdin)) goto invalid;
        ps_RoomBookingService_Inputs inputs = {0};
        ps_RoomBookingService_Outputs outputs;
        ps_RoomBookingService_State next;
        const char *sep = " \t\r\n";
        if (!number(strtok(line, sep), &inputs.i_action)) goto invalid;
        if (!number(strtok(NULL, sep), &inputs.i_guest_number)) goto invalid;
        if (strtok(NULL, sep)) goto invalid;
        if (!ps_RoomBookingService_step(state, inputs, &outputs, &next)) goto invalid;
        fputs("{", stdout);
        fputs("\"inputs\":", stdout);
        fputs("{", stdout);
        fputs("\"action\":", stdout);
        switch (inputs.i_action) {
        case 0: fputs("\"book\"", stdout); break;
        case 1: fputs("\"cancel\"", stdout); break;
        default: fputs("null", stdout); break;
        }
        fputs(",\"guest_number\":", stdout);
        printf("%" PRIu64, inputs.i_guest_number);
        fputs("}", stdout);
        fputs(",", stdout);
        fputs("\"outputs\":", stdout);
        fputs("{", stdout);
        fputs("\"room_is_free\":", stdout);
        fputs(outputs.o_room_is_free ? "true" : "false", stdout);
        fputs(",\"request_succeeds\":", stdout);
        fputs(outputs.o_request_succeeds ? "true" : "false", stdout);
        fputs("}", stdout);
        fputs(",\"next\":", stdout);
        fputs("{", stdout);
        fputs("\"owner\":", stdout);
        printf("%" PRIu64, next.s_owner);
        fputs("}", stdout);
        puts("}");
        state = next;
    }
    return ferror(stdin) || fflush(stdout) != 0;
invalid:
    fprintf(stderr, "Rejected line %zu. Expected legal input values in order: action guest_number\n", row);
    return 2;
}
