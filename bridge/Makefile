CFLAGS ?= -O2 -Wall -Wextra -mcpu=cortex-a72
aes67-bridge: aes67-bridge.c
	$(CC) $(CFLAGS) -o $@ $< -lasound -lm
clean:
	rm -f aes67-bridge
