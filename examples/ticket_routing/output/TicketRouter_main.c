/* Generated Plainstep trace runner. Enter unsigned decimal values, one step per line.
   Input order: outage_is_reported customer_needs_account_help question_concerns_an_invoice */
#include "TicketRouter.h"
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
    ps_TicketRouter_State state = ps_TicketRouter_initial();
    char line[4096];
    size_t row = 0;
    while (fgets(line, sizeof line, stdin)) {
        ++row;
        if (!strchr(line, '\n') && !feof(stdin)) goto invalid;
        ps_TicketRouter_Inputs inputs = {0};
        ps_TicketRouter_Outputs outputs;
        ps_TicketRouter_State next;
        const char *sep = " \t\r\n";
        uint64_t flag;
        if (!number(strtok(line, sep), &flag) || flag > 1) goto invalid;
        inputs.i_outage_is_reported = flag != 0;
        if (!number(strtok(NULL, sep), &flag) || flag > 1) goto invalid;
        inputs.i_customer_needs_account_help = flag != 0;
        if (!number(strtok(NULL, sep), &flag) || flag > 1) goto invalid;
        inputs.i_question_concerns_an_invoice = flag != 0;
        if (strtok(NULL, sep)) goto invalid;
        if (!ps_TicketRouter_step(state, inputs, &outputs, &next)) goto invalid;
        fputs("{", stdout);
        fputs("\"inputs\":", stdout);
        fputs("{", stdout);
        fputs("\"outage_is_reported\":", stdout);
        fputs(inputs.i_outage_is_reported ? "true" : "false", stdout);
        fputs(",\"customer_needs_account_help\":", stdout);
        fputs(inputs.i_customer_needs_account_help ? "true" : "false", stdout);
        fputs(",\"question_concerns_an_invoice\":", stdout);
        fputs(inputs.i_question_concerns_an_invoice ? "true" : "false", stdout);
        fputs("}", stdout);
        fputs(",", stdout);
        fputs("\"outputs\":", stdout);
        fputs("{", stdout);
        fputs("\"queue\":", stdout);
        switch (outputs.o_queue) {
        case 0: fputs("\"incident_response\"", stdout); break;
        case 1: fputs("\"account_support\"", stdout); break;
        case 2: fputs("\"billing\"", stdout); break;
        case 3: fputs("\"general_support\"", stdout); break;
        default: fputs("null", stdout); break;
        }
        fputs("}", stdout);
        fputs(",\"next\":", stdout);
        fputs("{", stdout);
        fputs("}", stdout);
        puts("}");
        state = next;
    }
    return ferror(stdin) || fflush(stdout) != 0;
invalid:
    fprintf(stderr, "Rejected line %zu. Expected legal input values in order: outage_is_reported customer_needs_account_help question_concerns_an_invoice\n", row);
    return 2;
}
