// fibonacci-hello: hello world + fibonacci calculator, with VMProtect markers
#include <cstdio>
#include <cstdlib>
#include <limits>
#include "VMProtectSDK.h"

static unsigned long long fibonacci(int n)
{
	unsigned long long a = 0, b = 1;
	for (int i = 0; i < n; i++) {
		unsigned long long t = a + b;
		a = b;
		b = t;
	}
	return a;
}

int main(int argc, char *argv[])
{
	printf("Hello, World!\n");

	int n = 10;
	if (argc > 1)
		n = atoi(argv[1]);
	if (n < 0 || n > 93) {
		fprintf(stderr, "usage: %s [0-93]\n", argv[0]);
		return 1;
	}

	unsigned long long result;
	VMProtectBeginUltra("fibonacci");
	result = fibonacci(n);
	VMProtectEnd();

	printf("fibonacci(%d) = %llu\n", n, result);
	return 0;
}
