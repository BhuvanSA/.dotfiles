# Created by newuser for 5.9
ZINIT_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}/zinit/zinit.git"

# Download Zinit, if it's not there yet
if [ ! -d "$ZINIT_HOME" ]; then
    mkdir -p "$(dirname $ZINIT_HOME)"
    git clone https://github.com/zdharma-continuum/zinit.git "$ZINIT_HOME"
fi

# Source/Load zinit
source "${ZINIT_HOME}/zinit.zsh"

zinit light zsh-users/zsh-syntax-highlighting
zinit light zsh-users/zsh-completions
zinit light zsh-users/zsh-autosuggestions

zinit snippet OMZP::git
zinit snippet OMZP::sudo
zinit snippet OMZP::command-not-found

# Load completions
autoload -U compinit && compinit

zinit cdreplay -q

# Keybindings
bindkey -e
bindkey '^p' history-search-backward 
bindkey '^n' history-search-forward

# History
HISTSIZE=5000
HISTFILE=~/.zsh_history
SAVEHIST=$HISTSIZE
HISTDUP=erase
setopt appendhistory
setopt sharehistory
setopt hist_ignore_space
setopt hist_ignore_all_dups
setopt hist_save_no_dups
setopt hist_find_no_dups

# Completion styling
zstyle ':completion:*' matcher-list 'm:{a-z}={A-Za-z}'
zstyle ':completion:*' list-colors "${(s.:.)LS_COLORS}"
zstyle ':completion:*' menu no
zstyle ':fzf-tab:complete:cd:*' fzf-preview 'ls --color $realpath'
zstyle ':fzf-tab:complete:__zoxide_z:*' fzf-preview 'ls --color $realpath'

# Alias
alias ls='ls --color'
alias c='clear'

# Add local bin to PATH
export PATH="$HOME/.dotfiles/bin:$PATH"

# Cargo-installed binaries (e.g. claude-worklog)
export PATH="$HOME/.cargo/bin:$PATH"

# User-installed CLIs (uv tools, Antigravity `agy`, etc.)
export PATH="$HOME/.local/bin:$PATH"

# Local secrets (untracked) — Jira/Slack tokens for claude-worklog, etc.
[ -f "$HOME/.config/claude-worklog/secrets.env" ] && source "$HOME/.config/claude-worklog/secrets.env"

export EDITOR="zeditor --wait"
export VISUAL="zeditor --wait"

export COLORTERM=truecolor

eval "$(fzf --zsh)"

if [ "$TERM_PROGRAM" != "Apple_Terminal" ]; then
  eval "$(oh-my-posh init zsh --config $HOME/.dotfiles/configs/ohmyposh/zen.toml)"
fi

# zoxide — replaces `cd` with smart jumping (`cd foo` jumps to best match, `cdi` for interactive picker)
# Must stay at the end of the file, after other shell hooks.
eval "$(zoxide init --cmd cd zsh)"
